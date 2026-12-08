import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { describe, expect, it, vi } from "vitest";
import type { CredentialSource } from "@/components/admin/credential-source-field";
import type { SsoProtocol } from "@/lib/api";
import { render, screen, waitFor } from "@/test/test-utils";
import {
  type SsoFormValues,
  SsoSettingsFields,
  type SsoSettingsFieldsProps,
  toSsoBody,
  toSsoFormValues,
} from "./sso-settings-fields";

/** Mounts the fields on a real form, as the Admin Settings page does. */
function Harness(
  props: Pick<
    SsoSettingsFieldsProps,
    "redirectUri" | "subdomainRedirectUri" | "secretSaved" | "spEntityId" | "acsUrl"
  > & { initialProtocol?: SsoProtocol }
) {
  const { initialProtocol = "oidc", ...rest } = props;
  const [protocol, setProtocol] = useState<SsoProtocol>(initialProtocol);
  const { register } = useForm({
    defaultValues: {
      ssoEnabled: false,
      samlIdpMetadata: "",
      oidcIssuer: "",
      oidcClientId: "",
      oidcClientSecret: "",
      ssoGroupsClaim: "groups",
      ssoTrustEmail: false,
    },
  });
  const [source, setSource] = useState<CredentialSource>("value");
  return (
    <SsoSettingsFields
      enabled={register("ssoEnabled")}
      protocol={protocol}
      onProtocolChange={setProtocol}
      samlMetadata={register("samlIdpMetadata")}
      issuer={register("oidcIssuer")}
      clientId={register("oidcClientId")}
      clientSecret={register("oidcClientSecret")}
      groupsClaim={register("ssoGroupsClaim")}
      trustEmail={register("ssoTrustEmail")}
      secretSource={{
        source,
        onSourceChange: setSource,
        secretRef: "",
        onSecretRefChange: () => {},
      }}
      {...rest}
    />
  );
}

/** Form values of a configured tenant, overridable per test. */
function values(overrides: Partial<SsoFormValues> = {}): SsoFormValues {
  return {
    ...toSsoFormValues({ oidcIssuer: "https://idp", oidcClientId: "a2flow" }),
    ...overrides,
  };
}

describe("toSsoFormValues", () => {
  it("starts on the secret when the client secret is referenced", () => {
    expect(toSsoFormValues({ oidcClientSecretRef: "idp/secret" })).toMatchObject({
      oidcClientSecretSource: "secret",
      oidcClientSecretRef: "idp/secret",
    });
    expect(toSsoFormValues({})).toMatchObject({
      oidcClientSecretSource: "value",
      oidcClientSecretRef: "",
    });
  });
});

describe("toSsoBody", () => {
  it("sends only the reference when the client secret comes from a secret", () => {
    const body = toSsoBody(
      values({
        oidcClientSecret: "typed",
        oidcClientSecretSource: "secret",
        oidcClientSecretRef: "idp/secret",
      })
    );
    expect(body.oidcClientSecretRef).toBe("idp/secret");
    expect(body).not.toHaveProperty("oidcClientSecret");
  });

  it("clears the reference when the client secret is entered", () => {
    const body = toSsoBody(values({ oidcClientSecret: "typed" }));
    expect(body).toMatchObject({ oidcClientSecret: "typed", oidcClientSecretRef: null });
  });

  it("sends the protocol and the trimmed SAML metadata, blank as null", () => {
    expect(
      toSsoBody(values({ ssoProtocol: "saml", samlIdpMetadata: "  <md:EntityDescriptor/> " }))
    ).toMatchObject({ ssoProtocol: "saml", samlIdpMetadata: "<md:EntityDescriptor/>" });
    expect(toSsoBody(values()).samlIdpMetadata).toBeNull();
  });
});

const URI = "https://a2flow.example.com/api/v1/auth/oidc/callback";

describe("SsoSettingsFields", () => {
  it("shows the redirect URI and copies it", async () => {
    const user = userEvent.setup();
    const writeText = vi.spyOn(navigator.clipboard, "writeText");
    const { store } = render(<Harness redirectUri={URI} secretSaved={false} />);

    expect(screen.getByText(URI)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Copy" }));

    await waitFor(() => expect(writeText).toHaveBeenCalledWith(URI));
    expect(store.getState().toast.items.at(-1)).toMatchObject({ variant: "success" });
  });

  it("shows the tenant-address redirect URI with its own copy button", async () => {
    const user = userEvent.setup();
    const writeText = vi.spyOn(navigator.clipboard, "writeText");
    const sub = "https://acme.a2flow.example.com/api/v1/auth/oidc/callback";
    render(<Harness redirectUri={URI} subdomainRedirectUri={sub} secretSaved={false} />);

    expect(screen.getByText(sub)).toBeInTheDocument();
    expect(screen.getByText("Redirect URI (tenant address)")).toBeInTheDocument();
    await user.click(screen.getAllByRole("button", { name: "Copy" })[1]);
    await waitFor(() => expect(writeText).toHaveBeenCalledWith(sub));
  });

  it("omits the tenant-address redirect URI when there is none", () => {
    render(<Harness redirectUri={URI} subdomainRedirectUri={null} secretSaved={false} />);

    expect(screen.queryByText("Redirect URI (tenant address)")).not.toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "Copy" })).toHaveLength(1);
  });

  it("warns that the base URL must be set when there is no redirect URI", () => {
    render(<Harness redirectUri={null} secretSaved={false} />);

    expect(screen.getByText(/base URL is not set/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Copy" })).not.toBeInTheDocument();
  });

  it("keeps the client secret empty and marks it saved when one is stored", () => {
    render(<Harness redirectUri={URI} secretSaved />);

    const secret = screen.getByLabelText("Client secret");
    expect(secret).toHaveValue("");
    expect(secret).toHaveAttribute("placeholder", expect.stringMatching(/^Saved/));
  });

  it("swaps the client secret input for a secret picker", async () => {
    const user = userEvent.setup();
    render(<Harness redirectUri={URI} secretSaved={false} />);

    await user.click(screen.getByRole("tab", { name: "Use a secret" }));

    expect(screen.queryByLabelText("Client secret")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Select secret…" })).toBeInTheDocument();
  });

  it("switches to the SAML fields and shows the addresses to register", async () => {
    const user = userEvent.setup();
    const entity = "https://a2flow.example.com/api/v1/auth/saml/acme";
    const acs = "https://a2flow.example.com/api/v1/auth/saml/acs";
    render(<Harness redirectUri={URI} spEntityId={entity} acsUrl={acs} secretSaved={false} />);

    expect(screen.getByLabelText("Issuer URL")).toBeInTheDocument();
    await user.click(screen.getByRole("tab", { name: "SAML 2.0" }));

    expect(screen.queryByLabelText("Issuer URL")).not.toBeInTheDocument();
    expect(screen.getByLabelText("IdP metadata (XML)")).toBeInTheDocument();
    expect(screen.getByText("Groups attribute")).toBeInTheDocument();
    expect(screen.getByText(entity)).toBeInTheDocument();
    expect(screen.getByText(acs)).toBeInTheDocument();
    expect(screen.queryByText(URI)).not.toBeInTheDocument();
  });

  it("warns about the base URL for SAML when there is no ACS URL", () => {
    render(<Harness redirectUri={URI} initialProtocol="saml" secretSaved={false} />);

    expect(screen.getByText(/base URL is not set/)).toBeInTheDocument();
  });
});
