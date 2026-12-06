---
title: Secret storage
sidebar_position: 8
---

# Secret storage

A [secret](../guides/secrets.md) is a named bundle of key/value entries, and every reference names exactly one entry — `${secret:name/key}` in an MCP server's headers or environment, a name and a key on an agent skill, on a tenant's single sign-on client secret or on its LLM API key. References are held by name and **resolved only when they are used**, so nothing that needs a credential ever stores one.

![Flowchart showing a secret reference branching by type: local decrypts the stored value, vault reads it live from Vault, and both feed whatever uses it: an MCP server connection, a skill repository clone, a single sign-on or a tenant's LLM.](./img/secrets-resolution.svg#gh-light-mode-only)
![Flowchart showing a secret reference branching by type: local decrypts the stored value, vault reads it live from Vault, and both feed whatever uses it: an MCP server connection, a skill repository clone, a single sign-on or a tenant's LLM.](./img/secrets-resolution-dark.svg#gh-dark-mode-only)

| | **Local** | **HashiCorp Vault** |
|---|---|---|
| What is stored | The entries themselves, each value encrypted | Only a KV v2 reference — a mount and a path |
| Where values come from | The encrypted store | Vault, read at the moment of resolution |
| How keys are listed | From the stored map, without decrypting anything | Read from Vault at that moment |
| What a client can read back | Keys only — never a value, plaintext or encrypted | Keys only |

## Local secrets

Values are encrypted in two layers. The deployment has one **master key**, and every tenant has its own **data key**, made when the tenant is created and stored encrypted with the master key. A tenant's values are encrypted with its own data key, so a value copied into another tenant's secret cannot be decrypted there.

| Key | Encrypts |
|---|---|
| The master key | Every tenant's data key; the platform's own settings — the SMTP password and the platform's LLM API key; the signing key of the authority that issues [tool certificates](./approvals.md); every user's [two-factor authentication](../guides/users-and-groups.md#two-factor-authentication) key, since an account that belongs to no tenant has no data key |
| A tenant's data key | That tenant's local secret values; the credentials stored on the tenant — its Vault credentials, its single sign-on client secret and its LLM API key; the private keys of its tool certificates |

The entry keys stay in plaintext beside them, which is what lets a picker list them without decrypting anything, and no value is ever handed back to a client in any form — which is why a local secret's detail page shows its keys with blank values.

The master key is resolved once per process: taken from the environment if it is set there, otherwise read from a key file, otherwise generated on first use and written to that file with a warning in the log.

The master key can be [rotated](../operations/configuration.md#rotating-the-master-key): previous keys keep decrypting while the backend re-encrypts, at startup, what they protect. The tenants' data keys do not change, so nothing a tenant owns is re-encrypted.

**Back that key up.** Losing it makes every tenant's data key undecryptable, and with them every stored local secret and credential — and, because the same key protects the signing key of the certificate authority, it also stops certificates from being issued or verified — which stops every MCP tool call. Both live in the [configuration reference](../operations/configuration.md#secret-management).

## HashiCorp Vault secrets

For a Vault-backed secret, A2Flow stores no values at all — only the mount and path to read them from. Both the values and the list of keys are fetched live each time they are needed, so rotating a value in Vault takes effect without touching A2Flow.

A secret is always read through the Vault of the tenant it belongs to. That is the tenant's **own** Vault when its admin has connected one under [Admin Settings](../guides/users-and-groups.md#tenant-vault), and otherwise the [global Vault](../guides/system-settings.md#global-vault) a Super Admin set up, logged in to with the tenant's [own credential](../guides/users-and-groups.md#global-vault-credential). Either authenticates with a static token or with AppRole credentials; an AppRole token is reused until its lease is nearly up and then refreshed by logging in again. On the global Vault every tenant has a credential of its own, so tenants are kept apart by the Vault policies attached to those credentials. With neither, a tenant's `vault`-type secrets cannot be resolved at all.

## Where resolution happens

| Consumer | Resolved when |
|---|---|
| An MCP server's header and environment values | The [gateway](./mcp-gateway-and-proxy.md) expands them for the connection the MCP proxy opens to that server |
| An agent skill's repository password | The repository is cloned or pulled |
| A tenant's single sign-on client secret | Someone signs in through [single sign-on](../guides/single-sign-on.md) |
| A tenant's LLM API key, set by its Admin | An agent of the tenant runs |

Because resolution is lazy, renaming or deleting a secret that something still references does not fail at edit time. The next use fails instead, naming the secret it could not find; the underlying reason stays in the server's log rather than being handed to the caller. A single sign-on attempt then ends with "Single sign-on is not available for this tenant.", and an agent stops with an error rather than running on the system's key.

The tenant's own credentials are the only settings that take a secret. The system-wide ones under [System Settings](../guides/system-settings.md) belong to no tenant and so cannot reference a tenant's secret; a Super Admin's LLM key for a tenant is not taken from one either, since that tenant's MCP servers could reference it.
