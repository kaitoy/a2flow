"""Tests for the SAML 2.0 primitives in :mod:`infrastructure.saml`."""

import base64
import zlib
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from lxml import etree

from infrastructure.saml import (
    SamlError,
    authn_request_url,
    parse_idp_metadata,
    validate_response,
)
from tests._saml_fake import IDP_ENTITY_ID, SSO_URL, FakeSamlIdp, new_signing_pair

SP = "https://app.example.com/api/v1/auth/saml/acme"
ACS = "https://app.example.com/api/v1/auth/saml/acs"
REQ = "_req123"


@pytest.fixture
def idp() -> FakeSamlIdp:
    """A fresh fake IdP."""
    return FakeSamlIdp()


def _validate(idp: FakeSamlIdp, response: str, **kwargs: Any) -> dict[str, Any]:
    args: dict[str, Any] = {
        "idp": parse_idp_metadata(idp.metadata()),
        "sp_entity_id": SP,
        "acs_url": ACS,
        "request_id": REQ,
        "groups_attribute": "groups",
    }
    args.update(kwargs)
    return validate_response(response, **args)


def _response(idp: FakeSamlIdp, **kwargs: Any) -> str:
    return idp.response(audience=SP, acs_url=ACS, request_id=REQ, **kwargs)


# --- metadata -----------------------------------------------------------------


def test_metadata_parsed(idp: FakeSamlIdp) -> None:
    parsed = parse_idp_metadata(idp.metadata())
    assert parsed.entity_id == IDP_ENTITY_ID
    assert parsed.sso_url == SSO_URL
    assert len(parsed.certs) == 1
    assert parsed.certs[0].startswith("-----BEGIN CERTIFICATE-----")


def test_metadata_inside_entities_descriptor(idp: FakeSamlIdp) -> None:
    wrapped = (
        '<md:EntitiesDescriptor xmlns:md="urn:oasis:names:tc:SAML:2.0:metadata">'
        + idp.metadata()
        + "</md:EntitiesDescriptor>"
    )
    assert parse_idp_metadata(wrapped).entity_id == IDP_ENTITY_ID


@pytest.mark.parametrize(
    ("mutate", "reason"),
    [
        (lambda m: m.replace("HTTP-Redirect", "SOAP"), "SingleSignOnService"),
        (lambda m: m.replace('use="signing"', 'use="encryption"'), "certificate"),
        (lambda m: m.replace(f'entityID="{IDP_ENTITY_ID}"', ""), "entityID"),
        (lambda m: m.replace(SSO_URL + '"', 'javascript:alert(1)"'), "http"),
        (lambda m: "<not-xml", "well-formed"),
        (
            lambda m: '<!DOCTYPE x [<!ENTITY e SYSTEM "file:///etc/passwd">]>' + m,
            "DOCTYPE",
        ),
    ],
)
def test_metadata_refused(idp: FakeSamlIdp, mutate: Any, reason: str) -> None:
    with pytest.raises(SamlError, match=reason):
        parse_idp_metadata(mutate(idp.metadata()))


# --- AuthnRequest -------------------------------------------------------------


def test_authn_request_url(idp: FakeSamlIdp) -> None:
    url, request_id = authn_request_url(
        parse_idp_metadata(idp.metadata()), sp_entity_id=SP, acs_url=ACS
    )
    parts = urlsplit(url)
    assert f"{parts.scheme}://{parts.netloc}{parts.path}" == SSO_URL
    raw = base64.b64decode(parse_qs(parts.query)["SAMLRequest"][0])
    request = etree.fromstring(zlib.decompress(raw, wbits=-15))
    assert request.get("ID") == request_id
    assert request.get("AssertionConsumerServiceURL") == ACS
    assert request.get("Destination") == SSO_URL
    issuer = request.find("{urn:oasis:names:tc:SAML:2.0:assertion}Issuer")
    assert issuer is not None and issuer.text == SP
    # No NameID format is asked for: an e-mail-only IdP could refuse the request.
    assert request.find("{urn:oasis:names:tc:SAML:2.0:protocol}NameIDPolicy") is None


# --- Response -----------------------------------------------------------------


def test_signed_assertion_accepted(idp: FakeSamlIdp) -> None:
    claims = _validate(
        idp,
        _response(
            idp,
            attributes={
                "http://schemas.xmlsoap.org/ws/2005/05/identity/claims/emailaddress": [
                    "u@example.com"
                ],
                "givenName": ["Ada"],
                "sn": ["Lovelace"],
                "groups": ["eng", "ops"],
            },
        ),
    )
    assert claims == {
        "sub": "user-1",
        "email": "u@example.com",
        "given_name": "Ada",
        "family_name": "Lovelace",
        "groups": ["eng", "ops"],
    }


def test_signed_response_accepted(idp: FakeSamlIdp) -> None:
    assert _validate(idp, _response(idp, sign_response=True))["sub"] == "user-1"


def test_email_name_id_used_as_email(idp: FakeSamlIdp) -> None:
    claims = _validate(
        idp,
        _response(
            idp,
            name_id="a@example.com",
            name_id_format="urn:oasis:names:tc:SAML:1.1:nameid-format:emailAddress",
            attributes={},
        ),
    )
    assert claims["email"] == "a@example.com"


def test_transient_name_id_refused(idp: FakeSamlIdp) -> None:
    transient = "urn:oasis:names:tc:SAML:2.0:nameid-format:transient"
    with pytest.raises(SamlError, match="transient"):
        _validate(idp, _response(idp, name_id_format=transient))


def test_groups_overage_marked(idp: FakeSamlIdp) -> None:
    claims = _validate(
        idp,
        _response(
            idp,
            attributes={
                "http://schemas.microsoft.com/claims/groups.link": ["https://graph"]
            },
        ),
    )
    assert "groups" in claims["_claim_names"]


def test_other_signer_refused(idp: FakeSamlIdp) -> None:
    with pytest.raises(SamlError, match="signature"):
        _validate(idp, _response(idp, signer=new_signing_pair()))


def test_tampered_assertion_refused(idp: FakeSamlIdp) -> None:
    xml = base64.b64decode(_response(idp)).decode().replace("user-1", "admin")
    with pytest.raises(SamlError, match="signature"):
        _validate(idp, base64.b64encode(xml.encode()).decode())


def test_unsigned_assertion_refused(idp: FakeSamlIdp) -> None:
    unsigned = idp.assertion(audience=SP, acs_url=ACS, request_id=REQ, sign=False)
    with pytest.raises(SamlError, match="signature"):
        _validate(idp, _response(idp, assertion_xml=unsigned))


def test_wrapped_second_assertion_refused(idp: FakeSamlIdp) -> None:
    """XSW: a forged unsigned assertion next to the genuine signed one."""
    forged = idp.assertion(
        audience=SP, acs_url=ACS, request_id=REQ, name_id="admin", sign=False
    )
    with pytest.raises(SamlError, match="exactly one Assertion"):
        _validate(idp, _response(idp, extra=forged))


def test_wrapped_assertion_in_signed_response_refused(idp: FakeSamlIdp) -> None:
    """XSW: the signed response is valid, but a forged assertion is nested deeper."""
    forged = idp.assertion(
        audience=SP, acs_url=ACS, request_id=REQ, name_id="admin", sign=False
    )
    xml = base64.b64decode(_response(idp, sign_response=True)).decode()
    xml = xml.replace(
        "</samlp:Response>",
        f"<samlp:Extensions>{forged}</samlp:Extensions></samlp:Response>",
    )
    with pytest.raises(SamlError, match="exactly one Assertion"):
        _validate(idp, base64.b64encode(xml.encode()).decode())


def test_encrypted_assertion_refused(idp: FakeSamlIdp) -> None:
    encrypted = (
        '<saml:EncryptedAssertion xmlns:saml="urn:oasis:names:tc:SAML:2.0:assertion"/>'
    )
    with pytest.raises(SamlError, match="encrypted"):
        _validate(idp, _response(idp, assertion_xml=encrypted))


@pytest.mark.parametrize(
    ("kwargs", "reason"),
    [
        ({"sp_entity_id": "https://other.example.com"}, "not addressed"),
        ({"acs_url": "https://other.example.com/acs"}, "bearer"),
        ({"request_id": "_other"}, "bearer"),
        ({"now": datetime.now(UTC) + timedelta(minutes=10)}, "expired"),
        ({"now": datetime.now(UTC) - timedelta(minutes=10)}, "not yet valid"),
    ],
)
def test_binding_checks(idp: FakeSamlIdp, kwargs: dict[str, Any], reason: str) -> None:
    with pytest.raises(SamlError, match=reason):
        _validate(idp, _response(idp), **kwargs)


def test_other_issuer_refused(idp: FakeSamlIdp) -> None:
    with pytest.raises(SamlError, match="issuer"):
        _validate(idp, _response(idp, issuer="https://evil.example.com"))


def test_failed_status_refused(idp: FakeSamlIdp) -> None:
    with pytest.raises(SamlError, match="status"):
        _validate(
            idp,
            _response(idp, status="urn:oasis:names:tc:SAML:2.0:status:Requester"),
        )


def test_not_base64_refused(idp: FakeSamlIdp) -> None:
    with pytest.raises(SamlError, match="base64"):
        _validate(idp, "!!!")
