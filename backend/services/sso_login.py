"""Where a single sign-on begins: find the tenant, then speak its protocol.

A tenant signs in over OIDC or SAML (:attr:`models.tenant.Tenant.sso_protocol`),
never both, so one entry point serves the login page and hands the sign-in to
:class:`services.oidc_login.OidcLoginService` or
:class:`services.saml_login.SamlLoginService`. Each protocol's callback goes to
its own service directly: the state cookie names the tenant.
"""

from models.tenant import SsoProtocol
from repositories.tenant import TenantRepository
from services.oidc_login import OidcLoginService
from services.saml_login import SamlLoginService
from services.sso import SsoErrorCode, SsoStart, refuse, sso_configured


class SsoLoginService:
    """Begins a tenant's sign-in over whichever protocol it is set up with."""

    def __init__(
        self,
        *,
        tenants: TenantRepository,
        oidc: OidcLoginService,
        saml: SamlLoginService,
    ) -> None:
        """Initialize the service.

        Args:
            tenants: Resolves the tenant by name.
            oidc: Starts an OpenID Connect sign-in.
            saml: Starts a SAML sign-in.
        """
        self._tenants = tenants
        self._oidc = oidc
        self._saml = saml

    async def sso_enabled(self, tenant_name: str) -> bool:
        """Return whether the tenant named ``tenant_name`` offers SSO sign-in.

        Backs the login page of a tenant subdomain, which sends the visitor
        straight to the identity provider when this is ``True``. It reveals
        only what that redirect reveals anyway: an unknown tenant, a disabled
        one, and one without a complete SSO configuration all read ``False``.

        Args:
            tenant_name: The tenant named by the subdomain.
        """
        tenant = await self._tenants.get_by_name(tenant_name)
        return tenant is not None and tenant.enabled and sso_configured(tenant)

    async def start(
        self, tenant_name: str, *, on_subdomain: bool = False, next_path: str = "/"
    ) -> SsoStart:
        """Begin a sign-in for the tenant named ``tenant_name``.

        Args:
            tenant_name: The tenant the user typed on the login screen, or the
                one its subdomain names.
            on_subdomain: Whether the sign-in started on the tenant's subdomain.
            next_path: The page to return to once signed in.

        Returns:
            Where to send the browser, and the state cookie to set.

        Raises:
            SsoLoginError: ``unavailable`` for an unknown or disabled tenant or
                any reason its protocol cannot begin -- indistinguishable on
                purpose.
        """
        tenant = await self._tenants.get_by_name(tenant_name)
        if tenant is None or not tenant.enabled:
            raise refuse(
                SsoErrorCode.unavailable,
                tenant.id if tenant else None,
                "unknown or disabled tenant",
            )
        service = self._saml if tenant.sso_protocol == SsoProtocol.saml else self._oidc
        return await service.start(
            tenant, on_subdomain=on_subdomain, next_path=next_path
        )
