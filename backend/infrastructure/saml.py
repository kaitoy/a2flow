"""SAML 2.0 service-provider primitives: IdP metadata, AuthnRequest, Response checks.

This module is the only code that decides whether a SAML assertion from a
tenant's identity provider is trusted, so, like :mod:`infrastructure.oidc_client`,
it is deliberately small and strict:

* XML is parsed with entity resolution, DTD loading and network access off, and
  a document carrying a ``DOCTYPE`` is refused outright;
* the signature is checked with ``signxml`` against the certificates in the
  IdP metadata only, never a certificate the response carries, and the HMAC
  family and SHA-1 are refused;
* only what the signature covers is read afterwards (``signed_xml``), and the
  response must hold exactly one ``Assertion``, so a wrapped unsigned assertion
  (XML signature wrapping) is never the one trusted;
* the issuer, audience, validity window, and the bearer confirmation's
  recipient and ``InResponseTo`` are all verified;
* the ``NameID`` becomes the user's permanent link to the IdP, so a transient
  (per-session) one is refused. The request names no ``NameID`` format: an IdP
  set to send e-mail addresses may reject a request for persistent ones.

Only SP-initiated Web Browser SSO is supported: the AuthnRequest goes out
unsigned over HTTP-Redirect and the Response comes back over HTTP-POST.
Encrypted assertions are refused. Every failure surfaces as :class:`SamlError`,
whose message is for the server log only.
"""

import base64
import binascii
import secrets
import zlib
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from typing import Any
from urllib.parse import urlencode, urlsplit

from cryptography import x509
from cryptography.hazmat.primitives.serialization import Encoding
from lxml import etree
from signxml.exceptions import SignXMLException
from signxml.verifier import SignatureConfiguration, XMLVerifier

MD = "urn:oasis:names:tc:SAML:2.0:metadata"
DS = "http://www.w3.org/2000/09/xmldsig#"
SAMLP = "urn:oasis:names:tc:SAML:2.0:protocol"
SAML = "urn:oasis:names:tc:SAML:2.0:assertion"
BINDING_REDIRECT = "urn:oasis:names:tc:SAML:2.0:bindings:HTTP-Redirect"
BINDING_POST = "urn:oasis:names:tc:SAML:2.0:bindings:HTTP-POST"
_SUCCESS = "urn:oasis:names:tc:SAML:2.0:status:Success"
_BEARER = "urn:oasis:names:tc:SAML:2.0:cm:bearer"
_EMAIL_FORMAT = "urn:oasis:names:tc:SAML:1.1:nameid-format:emailAddress"
_TRANSIENT_FORMAT = "urn:oasis:names:tc:SAML:2.0:nameid-format:transient"

#: Largest IdP metadata document accepted, in bytes.
MAX_METADATA_BYTES = 256 * 1024
#: Largest base64-encoded ``SAMLResponse`` accepted, in characters.
MAX_RESPONSE_CHARS = 512 * 1024
_LEEWAY = timedelta(seconds=60)
_SUBJECT_MAX = 255
#: Signature methods a response may use: the ``signxml`` defaults (which
#: already exclude SHA-1) minus the HMAC family, which needs no IdP key at all.
_SIGNATURE_METHODS = frozenset(
    m for m in SignatureConfiguration().signature_methods if "hmac" not in m.value
)

#: Entra ID's marker that the groups did not fit in the token (overage).
GROUPS_LINK_ATTRIBUTE = "http://schemas.microsoft.com/claims/groups.link"
_CLAIM_ATTRIBUTES: dict[str, tuple[str, ...]] = {
    "email": (
        "email",
        "mail",
        "emailaddress",
        "http://schemas.xmlsoap.org/ws/2005/05/identity/claims/emailaddress",
        "urn:oid:0.9.2342.19200300.100.1.3",
    ),
    "given_name": (
        "given_name",
        "givenName",
        "firstName",
        "http://schemas.xmlsoap.org/ws/2005/05/identity/claims/givenname",
        "urn:oid:2.5.4.42",
    ),
    "family_name": (
        "family_name",
        "sn",
        "surname",
        "lastName",
        "http://schemas.xmlsoap.org/ws/2005/05/identity/claims/surname",
        "urn:oid:2.5.4.4",
    ),
    "name": (
        "name",
        "displayName",
        "cn",
        "http://schemas.microsoft.com/identity/claims/displayname",
        "urn:oid:2.16.840.1.113730.3.1.241",
    ),
    "preferred_username": (
        "preferred_username",
        "username",
        "uid",
        "http://schemas.xmlsoap.org/ws/2005/05/identity/claims/name",
        "urn:oid:0.9.2342.19200300.100.1.1",
    ),
}


class SamlError(Exception):
    """A SAML document was unusable or not trustworthy.

    The message is meant for the server log; never show it to the end user.
    """


@dataclass(frozen=True)
class SamlIdp:
    """The parts of an IdP's SAML metadata this app uses.

    Attributes:
        entity_id: The IdP's entity id, which an assertion's ``Issuer`` must equal.
        sso_url: Its HTTP-Redirect ``SingleSignOnService`` location.
        certs: Its signing certificates, PEM-encoded.
    """

    entity_id: str
    sso_url: str
    certs: tuple[str, ...]


def _parse(data: bytes) -> etree._Element:
    """Parse ``data`` with every external-resource feature off.

    Raises:
        SamlError: If it is not well-formed XML or declares a ``DOCTYPE``.
    """
    parser = etree.XMLParser(
        resolve_entities=False, no_network=True, load_dtd=False, huge_tree=False
    )
    try:
        root = etree.fromstring(data, parser)
    except etree.XMLSyntaxError as exc:
        raise SamlError(f"not well-formed XML: {exc}") from exc
    if root.getroottree().docinfo.doctype:
        raise SamlError("DOCTYPE is not allowed")
    return root


def _q(ns: str, name: str) -> str:
    """Return the Clark-notation tag ``{ns}name``."""
    return f"{{{ns}}}{name}"


@lru_cache(maxsize=64)
def parse_idp_metadata(xml: str) -> SamlIdp:
    """Read the IdP entity id, redirect SSO URL and signing certificates.

    Accepts an ``EntityDescriptor`` or an ``EntitiesDescriptor`` holding exactly
    one identity provider.

    Args:
        xml: The metadata document an admin pasted.

    Raises:
        SamlError: If the document is too large, malformed, or lacks an entity
            id, an http(s) HTTP-Redirect ``SingleSignOnService``, or a usable
            signing certificate.
    """
    data = xml.encode()
    if len(data) > MAX_METADATA_BYTES:
        raise SamlError("metadata is too large")
    root = _parse(data)
    if root.tag == _q(MD, "EntitiesDescriptor"):
        entities = [
            e
            for e in root.iter(_q(MD, "EntityDescriptor"))
            if e.find(_q(MD, "IDPSSODescriptor")) is not None
        ]
        if len(entities) != 1:
            raise SamlError("metadata must describe exactly one identity provider")
        entity = entities[0]
    elif root.tag == _q(MD, "EntityDescriptor"):
        entity = root
    else:
        raise SamlError("metadata root is not an EntityDescriptor")
    entity_id = (entity.get("entityID") or "").strip()
    if not entity_id:
        raise SamlError("metadata has no entityID")
    idp = entity.find(_q(MD, "IDPSSODescriptor"))
    if idp is None:
        raise SamlError("metadata has no IDPSSODescriptor")

    sso_url = next(
        (
            (s.get("Location") or "").strip()
            for s in idp.findall(_q(MD, "SingleSignOnService"))
            if s.get("Binding") == BINDING_REDIRECT
        ),
        "",
    )
    parts = urlsplit(sso_url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise SamlError("metadata has no http(s) HTTP-Redirect SingleSignOnService")

    certs: list[str] = []
    for key in idp.findall(_q(MD, "KeyDescriptor")):
        if key.get("use") not in (None, "signing"):
            continue
        for node in key.iter(_q(DS, "X509Certificate")):
            try:
                der = base64.b64decode("".join((node.text or "").split()))
                cert = x509.load_der_x509_certificate(der)
            except (binascii.Error, ValueError) as exc:
                raise SamlError(f"unusable signing certificate: {exc}") from exc
            certs.append(cert.public_bytes(Encoding.PEM).decode("ascii"))
    if not certs:
        raise SamlError("metadata has no signing certificate")
    return SamlIdp(entity_id=entity_id, sso_url=sso_url, certs=tuple(certs))


def _instant(value: datetime) -> str:
    """Format ``value`` as a SAML ``dateTime`` in UTC."""
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def authn_request_url(
    idp: SamlIdp, *, sp_entity_id: str, acs_url: str, now: datetime | None = None
) -> tuple[str, str]:
    """Build the HTTP-Redirect URL carrying an unsigned AuthnRequest.

    Args:
        idp: The identity provider.
        sp_entity_id: This app's entity id for the tenant (the ``Issuer``).
        acs_url: Where the IdP must POST the response.
        now: The issue instant; defaults to the current time.

    Returns:
        The URL to send the browser to, and the request's ``ID``, which the
        response's ``InResponseTo`` must repeat.
    """
    request_id = "_" + secrets.token_hex(20)
    request = etree.Element(_q(SAMLP, "AuthnRequest"), nsmap={"samlp": SAMLP})
    request.set("ID", request_id)
    request.set("Version", "2.0")
    request.set("IssueInstant", _instant(now or datetime.now(UTC)))
    request.set("Destination", idp.sso_url)
    request.set("AssertionConsumerServiceURL", acs_url)
    request.set("ProtocolBinding", BINDING_POST)
    issuer = etree.SubElement(request, _q(SAML, "Issuer"), nsmap={"saml": SAML})
    issuer.text = sp_entity_id
    deflate = zlib.compressobj(wbits=-15)
    raw = deflate.compress(etree.tostring(request)) + deflate.flush()
    query = urlencode({"SAMLRequest": base64.b64encode(raw).decode("ascii")})
    sep = "&" if urlsplit(idp.sso_url).query else "?"
    return f"{idp.sso_url}{sep}{query}", request_id


def _verified_assertion(root: etree._Element, certs: tuple[str, ...]) -> Any:
    """Verify the signature and return the one signed ``Assertion``.

    A signature directly on the ``Response`` covers its assertion; otherwise
    the assertion must carry its own. Either way only the signed subtree that
    ``signxml`` returns is used, and it must be what that signature sits in.
    """
    if sum(1 for _ in root.iter(_q(SAML, "Assertion"))) != 1:
        raise SamlError("response must contain exactly one Assertion")
    response_signed = root.find(_q(DS, "Signature")) is not None
    config = SignatureConfiguration(
        location="./" if response_signed else f"./{_q(SAML, 'Assertion')}/",
        signature_methods=_SIGNATURE_METHODS,
    )
    last: Exception | None = None
    for cert in certs:
        try:
            result = XMLVerifier().verify(root, x509_cert=cert, expect_config=config)
            break
        except (SignXMLException, ValueError) as exc:
            last = exc
    else:
        raise SamlError(f"signature verification failed: {last!r}")
    signed = getattr(result, "signed_xml", None)
    if signed is None:
        raise SamlError("signature covers no element")
    if not response_signed:
        if signed.tag != _q(SAML, "Assertion"):
            raise SamlError("assertion signature does not cover the assertion")
        return signed
    if signed.tag != _q(SAMLP, "Response"):
        raise SamlError("response signature does not cover the response")
    assertions = signed.findall(_q(SAML, "Assertion"))
    if len(assertions) != 1:
        raise SamlError("signed response must contain exactly one Assertion")
    return assertions[0]


def _time(value: str | None, what: str) -> datetime:
    """Parse a SAML ``dateTime``, treating a zone-less value as UTC."""
    try:
        parsed = datetime.fromisoformat((value or "").strip())
    except ValueError as exc:
        raise SamlError(f"unusable {what}: {value!r}") from exc
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _check_conditions(assertion: Any, sp_entity_id: str, now: datetime) -> None:
    """Check the assertion's validity window and audience restrictions."""
    conditions = assertion.find(_q(SAML, "Conditions"))
    if conditions is None:
        raise SamlError("assertion has no Conditions")
    if conditions.get("NotBefore") and now + _LEEWAY < _time(
        conditions.get("NotBefore"), "NotBefore"
    ):
        raise SamlError("assertion is not yet valid")
    if conditions.get("NotOnOrAfter") and now - _LEEWAY >= _time(
        conditions.get("NotOnOrAfter"), "NotOnOrAfter"
    ):
        raise SamlError("assertion has expired")
    restrictions = conditions.findall(_q(SAML, "AudienceRestriction"))
    if not restrictions:
        raise SamlError("assertion has no AudienceRestriction")
    for restriction in restrictions:
        audiences = {
            (a.text or "").strip() for a in restriction.findall(_q(SAML, "Audience"))
        }
        if sp_entity_id not in audiences:
            raise SamlError("assertion is not addressed to this service provider")


def _check_bearer(
    subject: Any, *, acs_url: str, request_id: str, now: datetime
) -> None:
    """Require one bearer confirmation for this ACS URL, request, and time."""
    for confirmation in subject.findall(_q(SAML, "SubjectConfirmation")):
        data = confirmation.find(_q(SAML, "SubjectConfirmationData"))
        if confirmation.get("Method") != _BEARER or data is None:
            continue
        expiry = data.get("NotOnOrAfter")
        if (
            data.get("Recipient") == acs_url
            and data.get("InResponseTo") == request_id
            and expiry
            and now - _LEEWAY < _time(expiry, "NotOnOrAfter")
        ):
            return
    raise SamlError("no bearer confirmation matches this request")


def _attributes(assertion: Any) -> dict[str, list[str]]:
    """Return the assertion's attribute values by ``Name`` (and ``FriendlyName``)."""
    attrs: dict[str, list[str]] = {}
    for attr in assertion.iterfind(
        f"{_q(SAML, 'AttributeStatement')}/{_q(SAML, 'Attribute')}"
    ):
        values = [
            text
            for v in attr.findall(_q(SAML, "AttributeValue"))
            if (text := (v.text or "").strip())
        ]
        for key in (attr.get("Name"), attr.get("FriendlyName")):
            if key:
                attrs.setdefault(key, []).extend(values)
    return attrs


def validate_response(
    saml_response: str,
    *,
    idp: SamlIdp,
    sp_entity_id: str,
    acs_url: str,
    request_id: str,
    groups_attribute: str,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Verify a base64 ``SAMLResponse`` and return its claims, OIDC-shaped.

    Args:
        saml_response: The ``SAMLResponse`` form field.
        idp: The tenant's identity provider.
        sp_entity_id: This app's entity id for the tenant (the audience).
        acs_url: The ACS URL the request named (the bearer recipient).
        request_id: The AuthnRequest ``ID`` (the bearer ``InResponseTo``).
        groups_attribute: The attribute listing the user's IdP groups.
        now: The current time; defaults to now.

    Returns:
        ``sub`` (the ``NameID``) plus, when present, ``email``, ``given_name``,
        ``family_name``, ``name``, ``preferred_username``, the groups under
        ``groups_attribute``, and ``_claim_names`` marking an Entra groups
        overage -- the shape :class:`services.sso.SsoAccountResolver` reads.
        ``email_verified`` is never set: SAML has no such statement.

    Raises:
        SamlError: If any check fails, or the ``NameID`` is transient.
    """
    if len(saml_response) > MAX_RESPONSE_CHARS:
        raise SamlError("response is too large")
    try:
        raw = base64.b64decode("".join(saml_response.split()), validate=True)
    except (binascii.Error, ValueError) as exc:
        raise SamlError("response is not base64") from exc
    root = _parse(raw)
    if root.tag != _q(SAMLP, "Response"):
        raise SamlError("not a SAML Response")
    if any(True for _ in root.iter(_q(SAML, "EncryptedAssertion"))):
        raise SamlError("encrypted assertions are not supported")
    status = root.find(f"{_q(SAMLP, 'Status')}/{_q(SAMLP, 'StatusCode')}")
    if status is None or status.get("Value") != _SUCCESS:
        raise SamlError(
            f"IdP status {status.get('Value') if status is not None else None!r}"
        )

    assertion = _verified_assertion(root, idp.certs)
    now = now or datetime.now(UTC)
    issuer = (assertion.findtext(_q(SAML, "Issuer")) or "").strip()
    if issuer != idp.entity_id:
        raise SamlError(f"issuer {issuer!r} does not match {idp.entity_id!r}")
    _check_conditions(assertion, sp_entity_id, now)
    subject = assertion.find(_q(SAML, "Subject"))
    name_id = subject.find(_q(SAML, "NameID")) if subject is not None else None
    if name_id is None:
        raise SamlError("assertion has no NameID")
    sub = (name_id.text or "").strip()
    if not sub or len(sub) > _SUBJECT_MAX:
        raise SamlError("unusable NameID")
    if name_id.get("Format") == _TRANSIENT_FORMAT:
        # A per-session id would link the account to this one sign-in only.
        raise SamlError("transient NameID; configure the IdP to send a stable one")
    _check_bearer(subject, acs_url=acs_url, request_id=request_id, now=now)

    attrs = _attributes(assertion)
    claims: dict[str, Any] = {"sub": sub}
    for claim, names in _CLAIM_ATTRIBUTES.items():
        value = next((attrs[n][0] for n in names if attrs.get(n)), None)
        if value is not None:
            claims[claim] = value
    if "email" not in claims and name_id.get("Format") == _EMAIL_FORMAT:
        claims["email"] = sub
    if groups_attribute in attrs:
        claims[groups_attribute] = attrs[groups_attribute]
    if GROUPS_LINK_ATTRIBUTE in attrs:
        claims["_claim_names"] = {groups_attribute: GROUPS_LINK_ATTRIBUTE}
    return claims
