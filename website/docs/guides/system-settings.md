---
title: System Settings
sidebar_position: 13
---

# System Settings

System Settings is where the mail server that [notification email](./notifications.md#email-delivery) goes through, and the global HashiCorp Vault, are configured. There is exactly one settings record for the whole deployment, seeded on first startup with email delivery **off**, so a fresh install keeps notifications in-app until an operator turns it on. The address users open A2Flow at is not configured here: an operator sets it when deploying — see [Server settings](../operations/configuration.md#server-settings).

It also holds the [LLM](#llm) every tenant's agents run on, unless the tenant has been given one of its own.

Open **System Settings** in the admin sidebar. Like [Tenants](./users-and-groups.md#tenants), this section is restricted to **Super Admin** — the settings are platform-wide rather than tenant-scoped, so there is no tenant-admin carve-out, and even reading them is refused for anyone else.

## The settings

| Field | Purpose |
|---|---|
| **Send notifications by email** | The master switch. While it is off, notifications stay in-app and nothing is sent. |
| **SMTP Host** / **SMTP Port** | The relay to hand messages to. |
| **Security** | **STARTTLS** (default), **SSL/TLS** (implicit TLS), or **None**. |
| **SMTP Username** / **SMTP Password** | SMTP AUTH credentials. Leave the username empty for a relay that needs none. |
| **From Address** / **From Name** | The sender address, and the optional display name shown beside it. |

Switching delivery on without a host or a sender address is refused, so the form cannot be saved into a state that would silently fail later.

Every field here can also be set from the environment, so a deployment can ship its mail configuration rather than leaving it as a manual step — see [Notification email](../operations/configuration.md#notification-email). Those variables are re-applied on every startup, so a value set that way overwrites what was typed here.

The password is **write-only**, the same treatment [secrets](./secrets.md) and user passwords get: it is never shown back. Once one is stored the field shows blank with a "Saved" placeholder, and saving with it left empty keeps the stored password rather than clearing it.

## The global Vault {#global-vault}

The global Vault is the HashiCorp Vault (KV v2 only) that every tenant **without a Vault of its own** reads its [Vault-type secrets](./secrets.md) from. A tenant's admin can connect the tenant's own Vault instead under [Admin Settings](./users-and-groups.md#tenant-vault), and that one always takes precedence.

| Field | Purpose |
|---|---|
| **Global Vault Address** | The Vault's address, starting with `http://` or `https://`. Unlike a tenant's own Vault, it may be on a private network. Leave it empty and save to disconnect the global Vault. |

Only the address is set here. There is no shared credential: each tenant logs in with **a credential of its own**, which a Super Admin registers on the tenant's page (see [The global Vault credential](./users-and-groups.md#global-vault-credential)). A tenant without one cannot read the global Vault at all.

Tenants are kept apart **by Vault itself**: a secret is read from the **Vault Mount** and **Vault Path** it names, and the policies attached to the tenant's credential decide whether that read is allowed. Issue each tenant a credential whose policy covers only that tenant's data — for example, an AppRole per tenant with a policy like this for the `acme` tenant:

```hcl
path "secret/data/tenants/acme/*" {
  capabilities = ["read"]
}
```

## The tenant limit {#tenant-limit}

The **Maximum Number of Tenants** caps how many tenants the deployment may hold. Every tenant counts, disabled ones too. Leave the field empty for no limit, which is how a fresh install starts.

Once the limit is reached, no further tenant can be created: a Super Admin creating one under [Tenants](./users-and-groups.md#tenants) is refused with "The maximum number of tenants has been reached.", and a visitor [signing up](../getting-started/sign-up.md) is refused the same way. The sign-in page also stops offering **Create an account**. Lowering the limit below the current number removes no tenant; it only stops new ones. Raise it or empty the field to make room again.

## Document conversions per tenant {#document-conversions}

Before a [knowledge base](./knowledge-bases.md) source is read, its document is converted to text. **Document Conversions per Tenant** sets how many documents one tenant may convert at the same time on each server; it starts at 2. A source over that number waits its turn in **Reading**. It waits only for its own tenant's conversions: however many sources one tenant has queued, other tenants' sources keep converting alongside them.

There is no limit across tenants, so the number of conversions running at once on a server grows with the number of tenants adding documents. Each conversion may use up to about 1 GiB of memory. Keep the number low enough that the server has memory for the conversions of every tenant that may add documents at the same time.

## The privacy policy {#privacy-policy}

The **Privacy Policy URL** is the address of the page where the deployment's operator explains how users' personal data, such as their name and email address, is used. Once it is set, the sign-in page and the [sign-up](../getting-started/sign-up.md) page show a **Privacy Policy** link at the foot of the form, which opens the page in a new tab. The link appears at the main address and at every tenant's own address.

The address must start with `http://` or `https://`, and it may be on a private network. Leave the field empty and save to remove the link, which is how a fresh install starts.

## The LLM {#llm}

The LLM is the model every agent runs on, and the key it is reached with. What is set here is the **system's** LLM: a tenant uses it unless a Super Admin has given the tenant one of its own — see [The tenant's LLM](./users-and-groups.md#tenant-llm).

| Field | Purpose |
|---|---|
| **Model** | A Gemini model name such as `gemini-helium`, or `litellm:<provider>/<model>` for any other provider, for example `litellm:openai/gpt-6.2-sol`. Pick a common model from the field's suggestion list, or type any other name. Left empty, the built-in default model is used. |
| **API key** | The provider's API key. It is **write-only**, like the SMTP password: once one is stored the field shows blank with a "Saved" placeholder, and saving with it left empty keeps the stored key. Left empty with none stored, the key set in the server's environment for that provider is used. |
| **Who sets the LLM for new tenants** | The starting choice of **Who sets the LLM** for a tenant when it is created: **System default**, **Set by a Super Admin** or **Set by the tenant's Admin**, as on the [tenant's page](./users-and-groups.md#tenant-llm). It applies to every new tenant, including one created through [sign-up](../getting-started/sign-up.md), and changes no existing tenant. |

A change reaches a run the next time its agent answers; nothing needs a restart. Like the mail settings, both fields can also be set from the server's environment, which is re-applied on every startup and overwrites what was typed here — see [LLM](../operations/configuration.md#llm). Setting up a provider is covered in [LLM configuration](../getting-started/llm-configuration.md).

## Sign-up CAPTCHA {#captcha}

A Super Admin can require visitors to complete a CAPTCHA before creating an account through [sign-up](../getting-started/sign-up.md). A fresh install starts with **CAPTCHA Provider** set to **None** (disabled).

| Field | Purpose |
|---|---|
| **CAPTCHA Provider** | Choose **None**, **Cloudflare Turnstile**, **hCaptcha**, or **Google Cloud reCAPTCHA Enterprise**. |
| **Site Key** | Public key rendered in the sign-up page widget. Required when a provider is selected. |
| **Secret Key** / **API Key** | Shown as **Secret Key** for **Cloudflare Turnstile** and **hCaptcha**, and as **API Key** (a Google Cloud API key with reCAPTCHA Enterprise permission) for **Google Cloud reCAPTCHA Enterprise**. It is **write-only**, like the SMTP password: once stored the field shows blank with a "Saved — leave empty to keep it" placeholder, and saving with it left empty keeps the stored key. |
| **Google Cloud Project ID** | Shown only for **Google Cloud reCAPTCHA Enterprise**. The Google Cloud project ID that owns the site key (required). |
| **Key Type** | Shown only for **Google Cloud reCAPTCHA Enterprise**. Choose **Checkbox** (visitors complete an interactive checkbox challenge) or **Score-based** (requests are scored silently from 0.0 to 1.0). |
| **Minimum Score** | Shown only for **Google Cloud reCAPTCHA Enterprise** when **Key Type** is **Score-based**. Score from 0 to 1 required to pass verification (default 0.5). |

- Switching directly from one active provider to another requires entering a new **Secret Key** or **API Key**, so the previous provider's credential is not reused.
- Saving with **CAPTCHA Provider** set to **None** also clears the stored **Secret Key** or **API Key**, so turning CAPTCHA back on requires entering it again.
- **Clear CAPTCHA settings** asks for confirmation, resets **CAPTCHA Provider** to **None**, clears the stored **Site Key**, **Secret Key** / **API Key**, and **Google Cloud Project ID**, and resets **Key Type** to **Checkbox** and **Minimum Score** to 0.5.
- Like the mail and LLM settings, every field here can also be set from the server's environment, which is re-applied on every startup and overwrites what was typed here — see [CAPTCHA](../operations/configuration.md#captcha).

## Checking the configuration

**Send test email** delivers a fixed test message using the *saved* settings, so a misconfiguration surfaces immediately rather than the next time a workflow raises a notification.

1. Save the settings first — the test uses what is stored, not what is on screen.
2. Click **Send test email**.
3. Check your own inbox. The recipient is fixed to the signed-in super admin's own address and cannot be pointed anywhere else.

A relay failure comes back as an error on the page; the underlying reason is logged server-side.
