---
title: Single sign-on
sidebar_position: 3
---

# Single sign-on

Each [tenant](../concepts/tenants.md) can connect one **identity provider (IdP)** that speaks OpenID Connect or SAML 2.0 — Microsoft Entra ID, Okta, Keycloak, AD FS and the like. Its staff then sign in with their company account instead of a separate A2Flow password. The first sign-in creates the A2Flow account, and the IdP's groups decide which [user groups](./users-and-groups.md#user-groups) — and so which roles — the person holds.

Passwords keep working alongside single sign-on. Super Admin accounts belong to no tenant and always sign in with a password.

## How it works {#how-it-works}

```mermaid
sequenceDiagram
  participant B as Your browser
  participant A as A2Flow
  participant I as Your IdP
  B->>A: Enter the tenant name, press Sign in with SSO
  A-->>B: Send you to your IdP
  B->>I: Sign in with your company account
  I-->>B: Send you back to A2Flow
  B->>A: Hand over the IdP's answer
  A->>A: Find or create your account, update your groups
  A-->>B: You are signed in
```

## Before you start {#before-you-start}

- You need the `admin` role in the tenant.
- An operator must have set the deployment's base URL when deploying — see [Server settings](../operations/configuration.md#server-settings). While it is not set, **Admin Settings** shows a warning in place of the addresses to register at your IdP and single sign-on stays unavailable.
- With OpenID Connect, your IdP must be reachable from A2Flow on a public address. An IdP on a private network works only after the operator has allowed its host — see [Single sign-on](../operations/configuration.md#single-sign-on) in the configuration reference. With SAML, A2Flow never contacts the IdP: your browser carries everything between the two.
- With SAML, A2Flow must be opened over HTTPS (or at `localhost`): the browser only keeps the sign-in in progress across the IdP's return when the connection is secure.

To try single sign-on without an IdP of your own, start the Keycloak that comes with the Docker Compose stack — see [Try single sign-on with Keycloak](../getting-started/docker-compose.md#keycloak).

## Set it up {#set-it-up}

Open **Admin Settings** in the admin sidebar and find the **Single sign-on** section. Under **Protocol**, choose the one your IdP speaks — **OpenID Connect** or **SAML 2.0** — and follow the steps for it below. A tenant uses one protocol at a time.

These fields are the same for both protocols:

| Field | Notes |
|---|---|
| **Enable single sign-on** | The switch. Turning it on requires the chosen protocol's settings: with OpenID Connect the issuer URL, client ID and client secret, with SAML the IdP metadata. |
| **Protocol** | **OpenID Connect** or **SAML 2.0**. Switching keeps the other protocol's settings, so you need not enter them again, but saving a switch unlinks every account from its IdP identity — see [Things to know](#things-to-know). |
| **Groups claim** / **Groups attribute** | The name of the ID token claim (OpenID Connect) or assertion attribute (SAML) that lists a person's groups. `groups` unless your IdP uses another name. |
| **Trust e-mail addresses from this IdP** | Off by default. Lets A2Flow link an existing account by e-mail address even when the IdP does not mark the address as verified. Microsoft Entra ID needs it, and so does every SAML IdP, since SAML has no way to mark an address verified. |

### With OpenID Connect {#set-up-oidc}

1. At your IdP, register a new application for A2Flow — a web application with a client secret. Note its issuer URL, client ID and client secret.
2. In A2Flow, press **Copy** next to **Redirect URI** and register that address as the redirect URI of the application at your IdP. If your users open A2Flow at your tenant's own address, register **Redirect URI (tenant address)** too.
3. At your IdP, make the application's ID token carry the list of groups each person belongs to (the groups claim). Forgetting this strips roles — see [Things to know](#things-to-know).
4. Fill in the section, using the table below, and tick **Enable single sign-on**.
5. Save. Saving checks that the issuer URL is an allowed address — `https`, or a host the operator has allowed — and, when **Enable single sign-on** is ticked, that the issuer URL, client ID and client secret are filled in. It does not contact the IdP, so the real test is the last step.
6. On each user group that should follow an IdP group, open **User Groups**, open the group and fill in **IdP group** — see [Groups and roles](#groups-and-roles).
7. Try it: open the sign-in screen, enter the tenant name and press **Sign in with SSO**.

| Field | Notes |
|---|---|
| **Issuer URL** | The OpenID Connect issuer of your IdP, such as `https://idp.example.com`. |
| **Client ID** | The application's client ID at your IdP. |
| **Client secret** | Choose how it is provided. **Enter value**: write-only, never shown back; once saved, the field reads "Saved — leave empty to keep it". **Use a secret**: pick one entry of the tenant's [secrets](./secrets.md) — local or kept in HashiCorp Vault. It is read at every sign-in, so a secret rotated there takes effect without saving here again. |
| **Redirect URI** | Read-only. The address to register at your IdP; every tenant uses the same one. |
| **Redirect URI (tenant address)** | Read-only. Where a sign-in started at your tenant's own address returns to — see [At your tenant's address](#tenant-address). Register it too if your users open A2Flow there. Not shown when the deployment's address is an IP address. |

### With SAML {#set-up-saml}

1. In A2Flow, choose **SAML 2.0** under **Protocol**. The section shows **SP entity ID** and **ACS URL**.
2. At your IdP, register a new SAML application for A2Flow. Press **Copy** next to each and enter **SP entity ID** as the application's entity ID (also called identifier or audience) and **ACS URL** as its assertion consumer service URL (also called reply URL). If your users open A2Flow at your tenant's own address, add **ACS URL (tenant address)** as a second ACS URL.
3. At your IdP, make the assertion carry the person's e-mail address and the list of groups they belong to, as attributes. Forgetting the groups strips roles — see [Things to know](#things-to-know). The IdP must sign its answers, which every IdP does by default.
4. Download the IdP's SAML metadata — an XML document most IdPs offer as "Federation metadata" or "IdP metadata" — and paste the whole document into **IdP metadata (XML)**.
5. Fill in **Groups attribute** with the attribute name from step 3, tick **Trust e-mail addresses from this IdP** if existing accounts should be linked by e-mail address, and tick **Enable single sign-on**.
6. Save. Saving checks that the metadata names the IdP, its sign-in address and a signing certificate. It does not contact the IdP, so the real test is the last step.
7. On each user group that should follow an IdP group, open **User Groups**, open the group and fill in **IdP group** — see [Groups and roles](#groups-and-roles).
8. Try it: open the sign-in screen, enter the tenant name and press **Sign in with SSO**.

| Field | Notes |
|---|---|
| **IdP metadata (XML)** | The IdP's metadata document, pasted as it is. A2Flow reads the IdP's name, its sign-in address and its signing certificates from it, and accepts only answers signed with one of those certificates. |
| **SP entity ID** | Read-only. A2Flow's name for your tenant, to register at your IdP. Each tenant has its own. |
| **ACS URL** | Read-only. Where the IdP sends people back to; every tenant uses the same one. |
| **ACS URL (tenant address)** | Read-only. Where a sign-in started at your tenant's own address returns to — see [At your tenant's address](#tenant-address). Register it too if your users open A2Flow there. Not shown when the deployment's address is an IP address. |

A2Flow looks for the e-mail address and names under the attribute names IdPs commonly use — `email`, `mail`, `givenName`, `sn` and the claim names of Microsoft Entra ID and AD FS, among others — and takes the person's identity from the assertion's subject (the name ID). A transient name ID, which changes at every sign-in, is refused and the sign-in fails: set the IdP to send one that stays the same, such as a persistent ID or the e-mail address.

## Signing in {#signing-in}

On the sign-in screen, enter the tenant name in **Tenant** and press **Sign in with SSO**. The button stays disabled while **Tenant** is empty. You are sent to your IdP, sign in there, and come back signed in to A2Flow. Signing in with a username and password works as before.

Signing out of A2Flow does not sign you out of the IdP, so pressing **Sign in with SSO** again may take you straight back in.

### At your tenant's address {#tenant-address}

Each tenant can also be opened at its own address — the tenant name in front of the usual address, such as `acme.a2flow.example.com` — once the operator has set up DNS and a certificate for it. The sign-in screen there has no **Tenant** field:

| Your tenant | What happens |
|---|---|
| Single sign-on is on | You are sent straight to your IdP, without seeing the sign-in screen. If you arrived by a link on another site, the screen shows **Sign in with SSO** to press instead, so that site cannot start a sign-in for you. |
| Single sign-on is off | The screen asks only for **Username** and **Password**. |

When you sign out, A2Flow shows a page confirming it, with **Sign in again** to return to the sign-in screen. With single sign-on on, that takes you to your IdP, which may sign you straight back in.

When a single sign-on attempt fails, you are not sent to the IdP again. The screen shows **Sign in with SSO** instead, and **Sign in with password** reveals **Username** and **Password** for an account that has a password. You can also sign in with a password at the usual address, entering the tenant name in **Tenant**.

To sign in with a password without being sent to the IdP — for an account that has no IdP identity — add `?local` to the sign-in screen's address, such as `https://acme.a2flow.example.com/login?local`. The screen then opens with **Username** and **Password** shown.

## Sign-in error messages {#sign-in-errors}

A failed attempt returns you to the sign-in screen with one of these messages.

| Message | What it means and what to do |
|---|---|
| Single sign-on is not available for this tenant. | The tenant name is wrong, the tenant is disabled, its single sign-on is not set up or not switched on, its client secret comes from a secret that cannot be read — renamed, deleted, or in a Vault that cannot be reached — or its SAML metadata can no longer be read. A2Flow deliberately does not say which, so the message cannot be used to find out which tenants exist. Check the name, then ask your tenant admin. |
| Single sign-on failed. Please try again. | The exchange with the IdP did not complete — with SAML, also when the IdP's answer is not signed with a certificate in the pasted metadata, is addressed to another SP entity ID or ACS URL, has expired, or was not asked for (a sign-in started from the IdP's own portal) — or the IdP sent no e-mail address or one that is not a usable address, or two accounts in the tenant share your e-mail address, or an account with your e-mail address is already linked to a different IdP identity, or the IdP's e-mail address is not trusted and an A2Flow account with that address already exists. In the last case ask your tenant admin to turn on **Trust e-mail addresses from this IdP**, or to change the e-mail address of one of the two accounts. Otherwise try again; if it keeps failing, ask your tenant admin to check the settings and the application registered at the IdP. |
| Your account is disabled. | Your A2Flow account or your whole tenant is disabled, or the account was deleted. An admin can switch the account on again with **Enabled**. |
| Your identity provider account is not allowed to sign in to A2Flow. | You have no A2Flow account yet and belong to no IdP group that a user group is mapped to — or the IdP left your group list out because you belong to very many groups. Ask the IdP's administrator to add you to a mapped group. |

## How people are matched to accounts {#account-matching}

At every sign-in A2Flow looks for the account in this order:

1. **An account already linked to this IdP identity** is used.
2. **An existing account with the same e-mail address** is linked, once. The address is compared without regard to case, and is accepted only when the IdP marks it as verified or **Trust e-mail addresses from this IdP** is on. Exactly one unlinked account must match; if two or more do, the sign-in fails.
3. **Otherwise a new account is created**, but only for a person who belongs to at least one IdP group that a user group is mapped to. Anyone else is refused. A new account is never created for an e-mail address that an account in the tenant already has, nor when the IdP's e-mail address is not a usable address; the sign-in fails instead.

A new account takes its username from the IdP's preferred username, else from the part of the e-mail address before the `@`. Characters other than letters, digits, `.`, `_` and `-` are dropped, the name falls back to `user` when too little is left, and `-2`, `-3` and so on are added when the name is taken. The first and last name come from the IdP. The account has no direct roles and no password: its roles come from its groups, and an admin can set a password later as a fallback, which the user must change at their next sign-in.

The names and e-mail address of an existing account are never overwritten from the IdP.

## Groups and roles {#groups-and-roles}

On each user group, **IdP group** holds the value that the IdP's groups claim (or, with SAML, groups attribute) lists for that group. Microsoft Entra ID sends the group's object id, not its name, so enter that id. The match is exact and case-sensitive.

At every SSO sign-in, for each user group that has an **IdP group**:

- the person joins the group when the claim contains the value, and
- leaves it when the claim does not.

User groups with no **IdP group**, and roles granted directly on an account, are never touched. Group changes made at the IdP take effect at the person's next SSO sign-in, not at once.

The members of a group with an **IdP group** are managed by the IdP and cannot be edited by hand. On the group's page the **Members** list is read-only and says "Managed by your IdP", and such a group cannot be added to or removed from a user's **Groups** either. If you fill in **IdP group** on a group that already has members, they stay until each one's next SSO sign-in.

## Things to know {#things-to-know}

| Situation | What happens |
|---|---|
| The IdP sends no groups claim, or the **Groups claim** (or **Groups attribute**) name does not match | Every person who signs in is removed from every mapped group and loses the roles those groups gave. Check the claim at the IdP before enabling single sign-on. |
| Microsoft Entra ID | It sends group object ids, not names. For a person in very many groups it leaves the list out. A2Flow then keeps that person's current memberships and cannot create a new account for them. With SAML, its groups attribute is named `http://schemas.microsoft.com/ws/2008/06/identity/claims/groups`; enter that in **Groups attribute**. |
| You change **Protocol**, **Issuer URL** or **Client ID**, or paste metadata of a different IdP | Every account in the tenant is unlinked from its IdP identity, because the IdP issues different identities for a different application. Pasting new metadata of the same IdP — after it renewed its certificate — keeps the links. People are linked again by e-mail address at their next sign-in, which needs a trusted address (marked verified by the IdP, or **Trust e-mail addresses from this IdP** on). Otherwise the sign-in fails, because the old account still has that address. |
| Someone is removed at the IdP | They can no longer sign in through SSO, but A2Flow does not disable their account. Clear **Enabled** on it to block password sign-in too. |
| An account carries the **SSO** badge | It has signed in through single sign-on. The badge appears in the **Users** list and on the account's detail page. |
| Your users open A2Flow at your tenant's own address | A single sign-on started there returns there, through **Redirect URI (tenant address)** or **ACS URL (tenant address)**. Until that address is registered at your IdP, the IdP refuses the sign-in. |
| The SAML IdP renews its signing certificate | Sign-ins fail until you paste the IdP's new metadata into **IdP metadata (XML)**. Many IdPs publish the new certificate ahead of the switch; pasting the metadata then keeps sign-ins working throughout. |
| A sign-in is started from the IdP's own portal (an app launcher) | It is refused: A2Flow accepts only answers to a sign-in that began at A2Flow's sign-in screen. Point the portal's tile at A2Flow's address instead. |
| The SAML IdP encrypts its assertions | The sign-in fails: A2Flow accepts signed, unencrypted assertions only. Turn assertion encryption off for the A2Flow application. |
