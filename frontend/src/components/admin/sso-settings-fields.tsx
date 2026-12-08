/**
 * @module SsoSettingsFields — Shared schema helpers and field set for a
 * tenant's single sign-on (OpenID Connect or SAML 2.0), edited on the Admin
 * Settings page.
 */
"use client";

import type { UseFormRegisterReturn } from "react-hook-form";
import { z } from "zod";
import {
  type CredentialSourceBinding,
  CredentialSourceField,
  credentialSourceSchema,
  initialCredentialSource,
  refineCredentialSource,
} from "@/components/admin/credential-source-field";
import { FormField } from "@/components/admin/form-field";
import { ReadOnlyField } from "@/components/admin/read-only-field";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { PasswordInput } from "@/components/ui/password-input";
import { SegmentedControl, type SegmentedOption } from "@/components/ui/segmented-control";
import { Textarea } from "@/components/ui/textarea";
import { useT } from "@/i18n/provider";
import type { AdminSettings, AdminSettingsUpdate, SsoProtocol } from "@/lib/api";
import { useAppDispatch } from "@/store/hooks";
import { showToast } from "@/store/toastSlice";

/** The protocols a tenant's IdP may speak; labels are catalog keys, translated by `SegmentedControl`. */
const PROTOCOL_OPTIONS: ReadonlyArray<SegmentedOption<SsoProtocol>> = [
  { value: "oidc", label: "adminSettings.sso.protocolOidc" },
  { value: "saml", label: "adminSettings.sso.protocolSaml" },
];

/**
 * Zod shape for the SSO fields, held as plain strings and booleans in the
 * form. Spread into a page's schema; the backend checks the cross-field
 * enable rule (and that the SAML metadata is usable) when the settings are saved.
 */
export const ssoShape = {
  ssoEnabled: z.boolean(),
  ssoProtocol: z.enum(["oidc", "saml"]),
  samlIdpMetadata: z.string(),
  oidcIssuer: z.string(),
  oidcClientId: z.string(),
  oidcClientSecret: z.string(),
  oidcClientSecretSource: credentialSourceSchema,
  oidcClientSecretRef: z.string(),
  ssoGroupsClaim: z.string(),
  ssoTrustEmail: z.boolean(),
};

/** Form values for the SSO fields. */
export type SsoFormValues = z.infer<z.ZodObject<typeof ssoShape>>;

/**
 * Convert stored settings into form values. The client secret field always
 * starts blank, since the secret is write-only; a referenced secret starts the
 * form on "Use a secret".
 *
 * @param settings - The stored settings.
 * @returns The form values.
 */
export function toSsoFormValues(settings: Partial<AdminSettings>): SsoFormValues {
  return {
    ssoEnabled: settings.ssoEnabled ?? false,
    ssoProtocol: settings.ssoProtocol ?? "oidc",
    samlIdpMetadata: settings.samlIdpMetadata ?? "",
    oidcIssuer: settings.oidcIssuer ?? "",
    oidcClientId: settings.oidcClientId ?? "",
    oidcClientSecret: "",
    oidcClientSecretSource: initialCredentialSource(settings.oidcClientSecretRef),
    oidcClientSecretRef: settings.oidcClientSecretRef ?? "",
    ssoGroupsClaim: settings.ssoGroupsClaim ?? "groups",
    ssoTrustEmail: settings.ssoTrustEmail ?? false,
  };
}

/**
 * Require a secret to be chosen once the OIDC client secret is to come from one.
 *
 * @param values - The SSO fields of the form.
 * @param ctx - The refinement context to report issues on.
 */
export function refineSso(values: SsoFormValues, ctx: z.RefinementCtx): void {
  if (values.ssoProtocol !== "oidc") return;
  refineCredentialSource(
    values.oidcClientSecretSource,
    values.oidcClientSecretRef,
    "oidcClientSecretRef",
    ctx
  );
}

/**
 * Convert form values into the request body fields. A blank client secret and
 * a blank groups claim are omitted so the backend keeps what it holds; a blank
 * issuer, client id or SAML metadata clears the stored one. With "Use a
 * secret" only the reference is sent (the backend then drops the stored
 * secret); with "Enter value" the reference is cleared. The OIDC fields are
 * sent whichever protocol is chosen, so switching back loses nothing.
 *
 * @param values - The form values.
 * @returns The SSO fields of the body.
 */
export function toSsoBody(values: SsoFormValues): AdminSettingsUpdate {
  const body: AdminSettingsUpdate = {
    ssoEnabled: values.ssoEnabled,
    ssoProtocol: values.ssoProtocol,
    samlIdpMetadata: values.samlIdpMetadata.trim() || null,
    oidcIssuer: values.oidcIssuer.trim() || null,
    oidcClientId: values.oidcClientId.trim() || null,
    ssoTrustEmail: values.ssoTrustEmail,
  };
  if (values.oidcClientSecretSource === "secret") {
    if (values.oidcClientSecretRef) body.oidcClientSecretRef = values.oidcClientSecretRef;
  } else {
    body.oidcClientSecretRef = null;
    if (values.oidcClientSecret !== "") body.oidcClientSecret = values.oidcClientSecret;
  }
  if (values.ssoGroupsClaim.trim() !== "") body.ssoGroupsClaim = values.ssoGroupsClaim.trim();
  return body;
}

/** Props for {@link SsoSettingsFields}. */
export interface SsoSettingsFieldsProps {
  /** `register("ssoEnabled")` from the page's `useForm`. */
  enabled: UseFormRegisterReturn;
  /** The protocol chosen, `watch("ssoProtocol")`. */
  protocol: SsoProtocol;
  /** Called with the protocol the admin picks. */
  onProtocolChange: (protocol: SsoProtocol) => void;
  /** `register("samlIdpMetadata")` from the page's `useForm`. */
  samlMetadata: UseFormRegisterReturn;
  /** `register("oidcIssuer")` from the page's `useForm`. */
  issuer: UseFormRegisterReturn;
  /** `register("oidcClientId")` from the page's `useForm`. */
  clientId: UseFormRegisterReturn;
  /** `register("oidcClientSecret")` from the page's `useForm`. */
  clientSecret: UseFormRegisterReturn;
  /** `register("ssoGroupsClaim")` from the page's `useForm`. */
  groupsClaim: UseFormRegisterReturn;
  /** `register("ssoTrustEmail")` from the page's `useForm`. */
  trustEmail: UseFormRegisterReturn;
  /** Whether an OIDC client secret is already stored. */
  secretSaved: boolean;
  /** Whether the client secret is entered or read from a secret, and which. */
  secretSource: CredentialSourceBinding;
  /** The OIDC callback URL to register at the IdP, or `null` while the deployment's base URL is unset. */
  redirectUri: string | null;
  /**
   * The OIDC callback URL for sign-ins started at the tenant's own address, or
   * `null` when the deployment has no such address (no base URL, or one on an
   * IP address).
   */
  subdomainRedirectUri?: string | null;
  /** The tenant's SAML entity ID, or `null` while the deployment's base URL is unset. */
  spEntityId?: string | null;
  /** The SAML ACS URL, or `null` while the deployment's base URL is unset. */
  acsUrl?: string | null;
  /** The SAML ACS URL on the tenant's own address, or `null` when there is none. */
  subdomainAcsUrl?: string | null;
}

/**
 * The SSO enable switch and the protocol choice, then that protocol's fields --
 * for OIDC the issuer, client id and write-only client secret, for SAML the
 * pasted IdP metadata -- the groups claim (or attribute), the trust-e-mail
 * switch, and the read-only addresses to register at the IdP, each with a copy
 * button (or a warning while the deployment's base URL is not set).
 */
export function SsoSettingsFields({
  enabled,
  protocol,
  onProtocolChange,
  samlMetadata,
  issuer,
  clientId,
  clientSecret,
  groupsClaim,
  trustEmail,
  secretSaved,
  secretSource,
  redirectUri,
  subdomainRedirectUri = null,
  spEntityId = null,
  acsUrl = null,
  subdomainAcsUrl = null,
}: SsoSettingsFieldsProps) {
  const t = useT();
  const saml = protocol === "saml";
  const baseUrlSet = saml ? acsUrl !== null && spEntityId !== null : redirectUri !== null;

  return (
    <>
      <h2 className="font-display text-lg font-semibold tracking-tight text-on-surface">
        {t("adminSettings.sso.title")}
      </h2>

      <Checkbox label={t("adminSettings.sso.enable")} {...enabled} />

      <FormField htmlFor="ssoProtocol" label={t("adminSettings.sso.protocol")}>
        <SegmentedControl
          options={PROTOCOL_OPTIONS}
          value={protocol}
          onChange={onProtocolChange}
          aria-label={t("adminSettings.sso.protocol")}
        />
      </FormField>

      {saml ? (
        <FormField htmlFor="samlIdpMetadata" label={t("adminSettings.sso.samlMetadata")}>
          <Textarea
            id="samlIdpMetadata"
            rows={6}
            spellCheck={false}
            className="font-mono text-xs sm:text-xs"
            placeholder={t("common.exampleValue", {
              value: t("adminSettings.sso.samlMetadataExample"),
            })}
            {...samlMetadata}
          />
          <p className="text-xs text-on-surface-variant">
            {t("adminSettings.sso.samlMetadataHint")}
          </p>
        </FormField>
      ) : (
        <>
          <FormField htmlFor="oidcIssuer" label={t("adminSettings.sso.issuerUrl")}>
            <Input
              id="oidcIssuer"
              placeholder={t("common.exampleValue", { value: "https://idp.example.com" })}
              {...issuer}
            />
            <p className="text-xs text-on-surface-variant">
              {t("adminSettings.sso.issuerUrlHint")}
            </p>
          </FormField>

          <FormField htmlFor="oidcClientId" label={t("adminSettings.sso.clientId")}>
            <Input id="oidcClientId" autoComplete="off" {...clientId} />
          </FormField>

          <CredentialSourceField
            htmlFor="oidcClientSecret"
            label={t("adminSettings.sso.clientSecret")}
            binding={secretSource}
          >
            <PasswordInput
              id="oidcClientSecret"
              autoComplete="new-password"
              placeholder={secretSaved ? t("common.savedLeaveEmptyToKeepIt") : ""}
              {...clientSecret}
            />
          </CredentialSourceField>
        </>
      )}

      <FormField
        htmlFor="ssoGroupsClaim"
        label={t(saml ? "adminSettings.sso.groupsAttribute" : "adminSettings.sso.groupsClaim")}
      >
        <Input id="ssoGroupsClaim" {...groupsClaim} />
        <p className="text-xs text-on-surface-variant">
          {t(saml ? "adminSettings.sso.groupsAttributeHint" : "adminSettings.sso.groupsClaimHint")}
        </p>
      </FormField>

      <div className="flex flex-col gap-1">
        <Checkbox label={t("adminSettings.sso.trustEmail")} {...trustEmail} />
        <p className="px-3 text-xs text-on-surface-variant">
          {t("adminSettings.sso.trustEmailHint")}
        </p>
      </div>

      {!baseUrlSet ? (
        <FormField
          htmlFor="ssoRedirectUri"
          label={t(saml ? "adminSettings.sso.acsUrl" : "adminSettings.sso.redirectUri")}
        >
          <p className="text-sm text-error">{t("adminSettings.sso.baseUrlMissing")}</p>
        </FormField>
      ) : saml ? (
        <>
          <CopyableUriField
            id="samlSpEntityId"
            label={t("adminSettings.sso.spEntityId")}
            hint={t("adminSettings.sso.spEntityIdHint")}
            uri={spEntityId ?? ""}
          />
          <CopyableUriField
            id="samlAcsUrl"
            label={t("adminSettings.sso.acsUrl")}
            hint={t("adminSettings.sso.acsUrlHint")}
            uri={acsUrl ?? ""}
          />
          {subdomainAcsUrl !== null && (
            <CopyableUriField
              id="samlSubdomainAcsUrl"
              label={t("adminSettings.sso.subdomainAcsUrl")}
              hint={t("adminSettings.sso.subdomainRedirectUriHint")}
              uri={subdomainAcsUrl}
            />
          )}
        </>
      ) : (
        <>
          <CopyableUriField
            id="oidcRedirectUri"
            label={t("adminSettings.sso.redirectUri")}
            hint={t("adminSettings.sso.redirectUriHint")}
            uri={redirectUri ?? ""}
          />
          {subdomainRedirectUri !== null && (
            <CopyableUriField
              id="oidcSubdomainRedirectUri"
              label={t("adminSettings.sso.subdomainRedirectUri")}
              hint={t("adminSettings.sso.subdomainRedirectUriHint")}
              uri={subdomainRedirectUri}
            />
          )}
        </>
      )}
    </>
  );
}

/** One read-only address to register at the IdP, with a button copying it to the clipboard. */
function CopyableUriField({
  id,
  label,
  hint,
  uri,
}: {
  id: string;
  label: string;
  hint: string;
  uri: string;
}) {
  const t = useT();
  const dispatch = useAppDispatch();

  async function copy() {
    try {
      await navigator.clipboard.writeText(uri);
      dispatch(showToast({ message: t("adminSettings.sso.copied") }));
    } catch {
      // Clipboard access can be refused; the URI is on screen to select by hand.
    }
  }

  return (
    <FormField htmlFor={id} label={label}>
      <div className="flex items-start gap-2">
        <ReadOnlyField className="min-w-0 flex-1">{uri}</ReadOnlyField>
        <Button type="button" variant="secondary" onClick={copy}>
          {t("adminSettings.sso.copy")}
        </Button>
      </div>
      <p className="text-xs text-on-surface-variant">{hint}</p>
    </FormField>
  );
}
