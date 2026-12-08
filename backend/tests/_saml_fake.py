"""A fake SAML 2.0 identity provider for tests.

:class:`FakeSamlIdp` owns a self-signed signing certificate, renders its
metadata, and builds signed ``SAMLResponse`` values with any part overridden.
Reused by the SAML primitives, sign-in service and router tests.
"""

import base64
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from lxml import etree
from signxml import methods
from signxml.signer import XMLSigner

IDP_ENTITY_ID = "https://idp.example.com/saml"
SSO_URL = "https://idp.example.com/saml/sso"
_EXC_C14N = "http://www.w3.org/2001/10/xml-exc-c14n#"
_PLACEHOLDER = (
    '<ds:Signature xmlns:ds="http://www.w3.org/2000/09/xmldsig#" Id="placeholder"/>'
)


def _instant(value: datetime) -> str:
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def new_signing_pair() -> tuple[rsa.RSAPrivateKey, x509.Certificate]:
    """Return a fresh RSA key and a self-signed certificate for it."""
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "fake-idp")])
    now = datetime.now(UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=1))
        .sign(key, hashes.SHA256())
    )
    return key, cert


class FakeSamlIdp:
    """An in-memory SAML IdP with one signing certificate.

    Attributes:
        entity_id: The IdP entity id its metadata and assertions carry.
        key: The signing key.
        cert: The signing certificate its metadata publishes.
    """

    def __init__(self, entity_id: str = IDP_ENTITY_ID) -> None:
        """Create the IdP with a fresh key and certificate."""
        self.entity_id = entity_id
        self.key, self.cert = new_signing_pair()

    def metadata(self, *, sso_url: str = SSO_URL) -> str:
        """Return the IdP's metadata document."""
        der = self.cert.public_bytes(serialization.Encoding.DER)
        b64 = base64.b64encode(der).decode()
        return f"""<md:EntityDescriptor xmlns:md="urn:oasis:names:tc:SAML:2.0:metadata"
    xmlns:ds="http://www.w3.org/2000/09/xmldsig#" entityID="{self.entity_id}">
  <md:IDPSSODescriptor protocolSupportEnumeration="urn:oasis:names:tc:SAML:2.0:protocol">
    <md:KeyDescriptor use="signing"><ds:KeyInfo><ds:X509Data>
      <ds:X509Certificate>{b64}</ds:X509Certificate>
    </ds:X509Data></ds:KeyInfo></md:KeyDescriptor>
    <md:SingleSignOnService Binding="urn:oasis:names:tc:SAML:2.0:bindings:HTTP-POST" Location="{sso_url}/post"/>
    <md:SingleSignOnService Binding="urn:oasis:names:tc:SAML:2.0:bindings:HTTP-Redirect" Location="{sso_url}"/>
  </md:IDPSSODescriptor>
</md:EntityDescriptor>"""

    def _sign(self, xml: str, ref_id: str, key: Any = None, cert: Any = None) -> str:
        signer = XMLSigner(
            method=methods.enveloped,
            signature_algorithm="rsa-sha256",
            digest_algorithm="sha256",
            c14n_algorithm=_EXC_C14N,
        )
        signed = signer.sign(
            etree.fromstring(xml),
            key=key or self.key,
            cert=[cert or self.cert],
            reference_uri=ref_id,
        )
        return str(etree.tostring(signed).decode())

    def assertion(
        self,
        *,
        audience: str,
        acs_url: str,
        request_id: str,
        name_id: str = "user-1",
        name_id_format: str = "urn:oasis:names:tc:SAML:2.0:nameid-format:persistent",
        issuer: str | None = None,
        attributes: dict[str, list[str]] | None = None,
        not_on_or_after: datetime | None = None,
        sign: bool = True,
        signer: tuple[Any, Any] | None = None,
    ) -> str:
        """Return one ``Assertion`` element as XML, signed unless ``sign`` is false."""
        now = datetime.now(UTC)
        end = _instant(not_on_or_after or now + timedelta(minutes=5))
        assertion_id = "_a" + secrets.token_hex(8)
        attrs = "".join(
            f'<saml:Attribute Name="{name}">'
            + "".join(f"<saml:AttributeValue>{v}</saml:AttributeValue>" for v in vals)
            + "</saml:Attribute>"
            for name, vals in (
                attributes if attributes is not None else {"email": ["u@example.com"]}
            ).items()
        )
        xml = f"""<saml:Assertion xmlns:saml="urn:oasis:names:tc:SAML:2.0:assertion"
    ID="{assertion_id}" Version="2.0" IssueInstant="{_instant(now)}">
  <saml:Issuer>{issuer or self.entity_id}</saml:Issuer>{_PLACEHOLDER if sign else ""}
  <saml:Subject>
    <saml:NameID Format="{name_id_format}">{name_id}</saml:NameID>
    <saml:SubjectConfirmation Method="urn:oasis:names:tc:SAML:2.0:cm:bearer">
      <saml:SubjectConfirmationData Recipient="{acs_url}" InResponseTo="{request_id}" NotOnOrAfter="{end}"/>
    </saml:SubjectConfirmation>
  </saml:Subject>
  <saml:Conditions NotBefore="{_instant(now - timedelta(minutes=1))}" NotOnOrAfter="{end}">
    <saml:AudienceRestriction><saml:Audience>{audience}</saml:Audience></saml:AudienceRestriction>
  </saml:Conditions>
  <saml:AttributeStatement>{attrs}</saml:AttributeStatement>
</saml:Assertion>"""
        if not sign:
            return xml
        key, cert = signer or (None, None)
        return self._sign(xml, assertion_id, key, cert)

    def response(
        self,
        *,
        audience: str,
        acs_url: str,
        request_id: str,
        sign_response: bool = False,
        status: str = "urn:oasis:names:tc:SAML:2.0:status:Success",
        extra: str = "",
        assertion_xml: str | None = None,
        **assertion_kwargs: Any,
    ) -> str:
        """Return a base64 ``SAMLResponse``.

        By default the assertion is signed; with ``sign_response`` the response
        is signed instead. ``extra`` is inserted verbatim after the assertion.
        """
        if assertion_xml is None:
            assertion_xml = self.assertion(
                audience=audience,
                acs_url=acs_url,
                request_id=request_id,
                sign=not sign_response,
                **assertion_kwargs,
            )
        response_id = "_r" + secrets.token_hex(8)
        xml = f"""<samlp:Response xmlns:samlp="urn:oasis:names:tc:SAML:2.0:protocol"
    xmlns:saml="urn:oasis:names:tc:SAML:2.0:assertion"
    ID="{response_id}" Version="2.0" IssueInstant="{_instant(datetime.now(UTC))}"
    Destination="{acs_url}" InResponseTo="{request_id}">
  <saml:Issuer>{self.entity_id}</saml:Issuer>{_PLACEHOLDER if sign_response else ""}
  <samlp:Status><samlp:StatusCode Value="{status}"/></samlp:Status>
  {assertion_xml}{extra}
</samlp:Response>"""
        if sign_response:
            xml = self._sign(xml, response_id)
        return base64.b64encode(xml.encode()).decode()
