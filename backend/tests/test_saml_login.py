"""Tests for SAML sign-in over HTTP: ``/auth/sso/start`` and ``/auth/saml/acs``.

The real auth dependencies run; only the database and the secret cipher are
replaced, and :class:`~tests._saml_fake.FakeSamlIdp` signs the responses. The
account-resolution rules themselves are shared with OIDC and covered by
``test_oidc_login.py``.
"""

import base64
import zlib
from collections.abc import AsyncGenerator
from dataclasses import dataclass
from http.cookies import Morsel, SimpleCookie
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
import pytest_asyncio
from cryptography.fernet import Fernet
from httpx import ASGITransport, AsyncClient
from lxml import etree
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from config import get_settings
from infrastructure.secret_cipher import SecretCipher
from models.tenant import SsoProtocol, Tenant
from models.user import SYSTEM_USER_ID, User
from models.user_group import UserGroup
from services.saml_login import STATE_COOKIE_NAME
from tests._engine import make_test_engine
from tests._saml_fake import SSO_URL, FakeSamlIdp, new_signing_pair
from tests._seed import seed_users

TENANT_ID = "t-acme"
BASE = "http://test"
ACS_PATH = "/api/v1/auth/saml/acs"
SP_ENTITY_ID = f"{BASE}/api/v1/auth/saml/acme"


@dataclass
class Ctx:
    """The HTTP client, the fake IdP, and the engine behind them."""

    client: AsyncClient
    idp: FakeSamlIdp
    engine: AsyncEngine


@pytest_asyncio.fixture()
async def ctx(monkeypatch: pytest.MonkeyPatch) -> AsyncGenerator[Ctx, None]:
    """Serve the app over a throwaway DB with tenant ``acme`` set up for SAML."""
    from dependencies.singletons import get_secret_cipher
    from infrastructure.database import get_session
    from main import app

    engine = await make_test_engine()
    await seed_users(engine, ids=())
    idp = FakeSamlIdp()
    monkeypatch.setenv("APP_BASE_URL", BASE)
    get_settings.cache_clear()
    async with AsyncSession(engine, expire_on_commit=False) as db:
        db.add(
            Tenant(
                id=TENANT_ID,
                name="acme",
                display_name="Acme",
                enabled=True,
                sso_enabled=True,
                sso_protocol=SsoProtocol.saml,
                saml_idp_metadata=idp.metadata(),
                created_by=SYSTEM_USER_ID,
                updated_by=SYSTEM_USER_ID,
            )
        )
        db.add(
            UserGroup(
                id="g-eng",
                name="Eng",
                idp_group="eng",
                roles=["developer"],
                tenant_id=TENANT_ID,
                created_by=SYSTEM_USER_ID,
                updated_by=SYSTEM_USER_ID,
            )
        )
        await db.commit()

    cipher = SecretCipher(Fernet.generate_key())

    async def override_get_session() -> AsyncGenerator[AsyncSession, None]:
        async with AsyncSession(engine, expire_on_commit=False) as session:
            yield session

    app.dependency_overrides[get_session] = override_get_session
    app.dependency_overrides[get_secret_cipher] = lambda: cipher
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url=BASE) as ac:
            yield Ctx(client=ac, idp=idp, engine=engine)
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


def set_cookies(resp: httpx.Response) -> dict[str, Morsel[str]]:
    """Return the cookies a response sets, by name."""
    jar: SimpleCookie = SimpleCookie()
    for header in resp.headers.get_list("set-cookie"):
        jar.load(header)
    return dict(jar)


async def start(c: Ctx) -> tuple[httpx.Response, str, str]:
    """Start a sign-in; return the response, the state cookie and the request ID."""
    resp = await c.client.get("/api/v1/auth/sso/start", params={"tenant": "acme"})
    assert resp.status_code == 302
    query = parse_qs(urlsplit(resp.headers["location"]).query)
    xml = zlib.decompress(base64.b64decode(query["SAMLRequest"][0]), wbits=-15)
    request_id = etree.fromstring(xml).get("ID")
    assert request_id
    return resp, set_cookies(resp)[STATE_COOKIE_NAME].value, request_id


async def post_acs(c: Ctx, cookie: str | None, saml_response: str) -> httpx.Response:
    """POST ``saml_response`` to the ACS, sending the state cookie by hand.

    By hand because it is ``Secure``, which httpx's jar withholds over http.
    """
    headers = {"cookie": f"{STATE_COOKIE_NAME}={cookie}"} if cookie else {}
    return await c.client.post(
        ACS_PATH, data={"SAMLResponse": saml_response}, headers=headers
    )


def respond(c: Ctx, request_id: str, **kwargs: object) -> str:
    """Return a signed response from the fake IdP to ``request_id``."""
    return c.idp.response(
        audience=SP_ENTITY_ID,
        acs_url=f"{BASE}{ACS_PATH}",
        request_id=request_id,
        attributes={"email": ["alice@x.com"], "groups": ["eng"]},
        **kwargs,  # type: ignore[arg-type]
    )


@pytest.mark.asyncio
async def test_start_redirects_to_idp_with_cross_site_state_cookie(ctx: Ctx) -> None:
    resp, _, _ = await start(ctx)
    location = urlsplit(resp.headers["location"])
    assert f"{location.scheme}://{location.netloc}{location.path}" == SSO_URL
    morsel = set_cookies(resp)[STATE_COOKIE_NAME]
    assert morsel["samesite"].lower() == "none"
    assert morsel["secure"]
    assert morsel["httponly"]
    assert morsel["path"] == ACS_PATH


@pytest.mark.asyncio
async def test_acs_signs_in_and_provisions_the_user(ctx: Ctx) -> None:
    _, cookie, request_id = await start(ctx)
    resp = await post_acs(ctx, cookie, respond(ctx, request_id))
    assert resp.status_code == 303
    assert resp.headers["location"] == "/"
    cookies = set_cookies(resp)
    assert cookies["a2flow_session"].value
    assert cookies[STATE_COOKIE_NAME]["max-age"] == "0"
    async with AsyncSession(ctx.engine) as db:
        user = (await db.exec(select(User).where(User.sso_subject == "user-1"))).one()
    assert user.email == "alice@x.com"
    assert user.tenant_id == TENANT_ID


@pytest.mark.asyncio
async def test_acs_returns_to_the_page_the_sign_in_started_from(ctx: Ctx) -> None:
    resp = await ctx.client.get(
        "/api/v1/auth/sso/start", params={"tenant": "acme", "next": "/workflows"}
    )
    cookie = set_cookies(resp)[STATE_COOKIE_NAME].value
    query = parse_qs(urlsplit(resp.headers["location"]).query)
    xml = zlib.decompress(base64.b64decode(query["SAMLRequest"][0]), wbits=-15)
    request_id = etree.fromstring(xml).get("ID") or ""
    resp = await post_acs(ctx, cookie, respond(ctx, request_id))
    assert resp.headers["location"] == "/workflows"


@pytest.mark.asyncio
async def test_replayed_response_is_refused(ctx: Ctx) -> None:
    _, cookie, request_id = await start(ctx)
    response = respond(ctx, request_id)
    assert "a2flow_session" in set_cookies(await post_acs(ctx, cookie, response))
    resp = await post_acs(ctx, cookie, response)
    assert resp.headers["location"] == "/login?sso_error=failed"
    assert "a2flow_session" not in set_cookies(resp)


@pytest.mark.asyncio
async def test_idp_initiated_response_is_refused(ctx: Ctx) -> None:
    resp = await post_acs(ctx, None, respond(ctx, "_unsolicited"))
    assert resp.status_code == 303
    assert resp.headers["location"] == "/login?sso_error=failed"


@pytest.mark.asyncio
async def test_response_to_another_request_is_refused(ctx: Ctx) -> None:
    _, cookie, _ = await start(ctx)
    resp = await post_acs(ctx, cookie, respond(ctx, "_someone_elses_request"))
    assert resp.headers["location"] == "/login?sso_error=failed"
    assert "a2flow_session" not in set_cookies(resp)


@pytest.mark.asyncio
async def test_forged_signature_is_refused(ctx: Ctx) -> None:
    _, cookie, request_id = await start(ctx)
    resp = await post_acs(
        ctx, cookie, respond(ctx, request_id, signer=new_signing_pair())
    )
    assert resp.headers["location"] == "/login?sso_error=failed"


@pytest.mark.asyncio
async def test_unmapped_user_is_not_permitted(ctx: Ctx) -> None:
    _, cookie, request_id = await start(ctx)
    response = ctx.idp.response(
        audience=SP_ENTITY_ID,
        acs_url=f"{BASE}{ACS_PATH}",
        request_id=request_id,
        attributes={"email": ["bob@x.com"], "groups": ["sales"]},
    )
    resp = await post_acs(ctx, cookie, response)
    assert resp.headers["location"] == "/login?sso_error=not_permitted"


@pytest.mark.asyncio
async def test_start_for_saml_tenant_with_bad_metadata_is_unavailable(
    ctx: Ctx,
) -> None:
    async with AsyncSession(ctx.engine) as db:
        tenant = await db.get(Tenant, TENANT_ID)
        assert tenant is not None
        tenant.saml_idp_metadata = "<broken"
        db.add(tenant)
        await db.commit()
    resp = await ctx.client.get("/api/v1/auth/sso/start", params={"tenant": "acme"})
    assert resp.headers["location"] == "/login?sso_error=unavailable"
