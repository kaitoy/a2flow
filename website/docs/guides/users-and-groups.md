---
title: Users, groups and tenants
sidebar_position: 2
---

# Users, groups and tenants

Three admin sections cover who may sign in and what they belong to: the individual accounts, the named bundles that grant roles in bulk, and the tenant every one of them sits inside.

![Flowchart showing a tenant containing users and user groups, group membership granting a user its group, and both the user's own roles and its groups' roles feeding the user's effective roles.](./img/users-groups-relationship.svg#gh-light-mode-only)
![Flowchart showing a tenant containing users and user groups, group membership granting a user its group, and both the user's own roles and its groups' roles feeding the user's effective roles.](./img/users-groups-relationship-dark.svg#gh-dark-mode-only)

A user belongs to at most one tenant and to any number of that tenant's groups. Every authorization check uses the **union** of the roles granted on the account and the roles inherited from its groups — see [Roles and authorization](../concepts/authorization.md).

## Users {#users}

Open **Users** in the admin sidebar to manage accounts. The list shows one row per account; clicking a username opens its detail page, where the same fields can be edited or the account deleted.

| Field | Notes |
|---|---|
| **Username** | Unique within the tenant. Not editable after creation. |
| **First Name** / **Last Name** | Shown together as the display name everywhere a user is named. |
| **Email** | Where notification email is sent. |
| **Password** | Never shown back. On edit, leaving it blank keeps the current password. Setting a new one signs the user out everywhere they are signed in. A password you set for someone else, on create or on edit, must be changed by that user at their next sign-in — see [A password set by an admin](#password-set-by-an-admin). |
| **Service account** | Set on create only. An account that cannot sign in and acts only through [Personal Access Tokens (PAT)](./personal-access-tokens.md#service-accounts), so it has no **Password** and no two-factor authentication. |
| **Enabled** | Clear it to block sign-in without deleting the account. In the list, a disabled account is shown muted and carries a small badge on its avatar, so the **Enabled** column itself can be hidden from the column picker. |
| **Email verified** | Unverified addresses are skipped by [email delivery](./notifications.md#email-delivery). See [Email verification](#email-verification). |
| **Roles** | Checkbox per role — see below. |
| **Groups** | Memberships, editable from either side. |

An account that has signed in through [single sign-on](./single-sign-on.md) carries an **SSO** badge in the list and on its detail page. Accounts created that way have no password until an admin sets one, which the user must then change at their next sign-in.

### Roles

The create form and the detail page carry a roles picker, one checkbox per role, and the list shows a **Roles** column.

- **Super Admin** is only offered to a signed-in Super Admin. Granting or revoking it otherwise is refused.
- Super Admin is mutually exclusive with every other role, so checking it disables the rest (and vice versa), with a hint explaining why.
- The Roles column cannot be sorted or filtered, because roles are stored as a list rather than as a single value.

**Roles from groups.** The picker edits **direct** grants only. Roles inherited from a [user group](./users-and-groups.md#user-groups) appear beneath it under **Roles from groups** as read-only chips — only editing the group can change them. The list's Roles column shows both, with inherited ones muted, so it stays obvious which grants this page can change.

### Groups

Current memberships show as removable chips; **Select groups…** opens a paged, filterable table of the tenant's groups for adding more. The button is hidden for a platform-scoped account (a Super Admin, or the seeded system user), which belongs to no tenant and so can never be a member. The same membership is editable from the [group's](./users-and-groups.md#user-groups) side.

### Impersonate

Rows you are allowed to impersonate carry an **Impersonate** action. It is hidden for your own row, for any Super Admin row, and — unless you are a Super Admin — for any Admin row. Confirming takes you to the welcome page acting as that user. See [Impersonation](../concepts/impersonation.md) for the full rules and for how to stop.

### Email verification

When you register a user, or change a user's **Email**, A2Flow mails that address a link. The address counts as verified once the user opens the link and presses **Verify email address**; they do not have to be signed in.

| Situation | What happens |
|---|---|
| The link is more than 24 hours old, or the address has changed since | The link is refused. Press **Send verification email** on the user's detail page to send a new one. |
| You change a verified address | **Email verified** is cleared, and the new address gets a link. |
| You check **Email verified** yourself | You vouch for the address, and no link is sent. |
| The account is a service account or a Super Admin | No link is sent. Check **Email verified** yourself. |
| Email delivery is off, or the deployment has no [base URL](../operations/configuration.md#server-settings) | No link is sent. Check **Email verified** yourself. |

An unverified user can still sign in; only [notification email](./notifications.md#email-delivery) is withheld. **Audit Logs** → **Emails** lists each message and whether it was sent.

### Deleting a user

Deleting an account that nothing else references removes it outright. An account that still owns records — anything it created or last updated — is kept instead, disabled and hidden from the user list, so the records it owns still resolve to a name. Either way the account can no longer sign in.

Records never show a raw user id. Every detail page and list resolves the owner to a name; two accounts get a label instead, because they own records across tenant boundaries: the internal account shows as **System User**, and a Super Admin you cannot see shows as **Super Admin**.

## Failed sign-ins {#failed-sign-ins}

Repeated wrong passwords lock an account for a while. After **Failed Sign-ins Before Lockout** failures for the same username (and tenant) within **Lockout Minutes** — 5 within 15 minutes unless the tenant changed them — the sign-in screen rejects even the correct password and says how many minutes to wait. The lock lifts once the oldest of those failures is **Lockout Minutes** old. Attempts sent at the same moment count the same way: no more passwords are checked than the limit allows, and the rest are refused as if the account were already locked.

Each tenant sets its own values. Open **Admin Settings** in the admin sidebar (the `admin` role is required) to change them for your tenant:

| Field | Notes |
|---|---|
| **Failed Sign-ins Before Lockout** | How many failures lock an account. 1 to 100; default 5. |
| **Lockout Minutes** | How many minutes failures are counted over, and how long a locked account stays locked. 1 to 1440 (one day); default 15. |

A Super Admin edits the same two fields on a tenant's detail page under **Tenants**, or opens **Admin Settings** while acting as the tenant. Accounts that belong to no tenant, such as `root`, always use the defaults.

A successful sign-in clears the account's failure count. A username that does not exist is locked after the same number of failures, so a lock never reveals whether an account exists. Nobody needs to unlock an account: the lock lifts on its own.

With [two-factor authentication](#two-factor-authentication), a wrong code counts as a failure too, and a correct password clears nothing until the code is accepted as well.

## Two-factor authentication {#two-factor-authentication}

With two-factor authentication on, signing in takes a code from an authenticator app on your phone as well as your password. Any app that reads a standard TOTP QR code works, including:

- Google Authenticator
- Microsoft Authenticator
- FreeOTP

It applies only to signing in with a password. Signing in through [single sign-on](./single-sign-on.md) never asks for a code: whether to ask for a second factor is up to the identity provider.

| Who | Where | What |
|---|---|---|
| You | The **Two-factor authentication** card on **Profile** | Turn it on or off for yourself |
| An `admin` | The **Two-factor authentication** checkbox on a user's detail page under **Users** | Turn it on or off for a user of the tenant |
| An `admin` | **Require two-factor authentication** in **Admin Settings** | Require it of everyone in the tenant |

### Turning it on {#turning-it-on}

1. Open **Profile** from the profile button in the app bar.
2. In the **Two-factor authentication** card, enter your **Current password** and click **Turn on**.

The app is not registered yet: you do that the next time you sign in. Until then the card says you will register an authenticator app the next time you sign in.

### Signing in with a code {#signing-in-with-a-code}

```mermaid
flowchart LR
  A[Username and password] --> B{App registered?}
  B -- No --> C[Scan the QR code<br/>and enter the code]
  B -- Yes --> D[Enter the code]
  C --> E[Signed in]
  D --> E
```

The first time, the sign-in page shows a QR code once the password is accepted:

1. In your authenticator app, add an account and scan the QR code. If the camera cannot read it, type in the key shown under it instead.
2. Enter the 6-digit code the app shows in **Authentication code** and click **Verify**.

From then on the page asks only for the code. Each code is accepted once, and only for about a minute and a half around the time the app shows it; if a code is refused, enter the next one. Enter the code within 5 minutes of the password, or sign in again from the start. **Back** returns to the password fields.

### Remembering a device {#remembering-a-device}

To skip the code on a device you use often, check **Remember this device for 30 days** before you click **Verify**. For the next 30 days that browser asks only for your password, even after you sign out. After that, enter a code and check the box again.

Do not check it on a shared computer. A browser remembers one user at a time: if someone else checks the box in the same browser, it asks you for a code again.

These make every device you had it remember ask for a code again:

- Your password is changed, by you or by an admin.
- Two-factor authentication is turned off, or you register a new app.

Clearing a browser's cookies does the same for that browser. If you lose a remembered device, change your password.

### Turning it off, and a lost phone {#turning-it-off}

To turn it off yourself, enter your **Current password** in the **Two-factor authentication** card and click **Turn off**. The registered app is removed with it.

If you lose your phone, ask an admin. On your detail page under **Users**, the admin clears **Two-factor authentication** and clicks **Save**, which removes the registered app. If you must keep using two-factor authentication, they check it again and save: you register a new app the next time you sign in. A **2FA** badge next to the avatar shows that a user has registered an app.

### Requiring it for the tenant {#requiring-it}

An admin opens **Admin Settings** and checks **Require two-factor authentication**. A Super Admin finds the same checkbox on a tenant's detail page under **Tenants**. From then on:

- Everyone in the tenant who signs in with a password needs a code. Anyone without a registered app registers one at their next sign-in.
- The **Two-factor authentication** card on **Profile** says the tenant requires it and offers no way to turn it off.
- Anyone already signed in stays signed in; the requirement applies from their next sign-in.

Accounts that belong to no tenant, such as `root`, are not affected by any tenant's setting, but can turn it on for themselves.

## The tenant's Vault {#tenant-vault}

The [Vault-type secrets](./secrets.md) of a tenant are read from a HashiCorp Vault (KV v2 only). A tenant can connect **its own** Vault; one that does not reads from the **global Vault** a Super Admin sets up under [System Settings](./system-settings.md#global-vault), logging in with the tenant's own [global Vault credential](#global-vault-credential).

```mermaid
flowchart LR
  S[Vault-type secret] --> Q{Tenant has its own Vault?}
  Q -- yes --> T[The tenant's Vault<br/>Vault Mount / Vault Path as set on the secret]
  Q -- no --> G[The global Vault<br/>Vault Mount / Vault Path as set on the secret,<br/>read with the tenant's own credential]
```

To connect the tenant's own Vault, open **Admin Settings** in the admin sidebar (the `admin` role is required). A Super Admin opens the same page while acting as the tenant.

| Field | Notes |
|---|---|
| **Vault Address** | The Vault's address, starting with `http://` or `https://`. It must be reachable on a public address: an address on a private network or the local machine is rejected. Leave it empty and save to disconnect the tenant's Vault, which also deletes the stored credential; the tenant then goes back to the global Vault. |
| **Vault Auth Method** | **Token** for a static token, or **AppRole** for a role id and secret id that A2Flow exchanges for a short-lived token. |
| **Vault Role ID** / **AppRole Mount** | AppRole only. The mount defaults to `approle`. |
| **Vault Token** / **Vault Secret ID** | The credential for the chosen method. It is never shown again: once saved, the field reads "Saved — leave empty to keep it". Switching the auth method or changing the **Vault Address** requires entering a new one. |

Saving an address without a credential, or AppRole without a role id, is rejected with an error. A tenant with neither its own Vault nor a credential for the global one cannot resolve its Vault-type secrets.

## The tenant's LLM {#tenant-llm}

Agents run on the LLM set under [System Settings](./system-settings.md#llm). A Super Admin can give a tenant its own instead — another model, or the tenant's own API key, for example to bill that tenant's usage separately — and decides who enters it.

Open the tenant under **Tenants** and choose **Who sets the LLM**:

| Option | What happens |
|---|---|
| **System default** | The tenant uses the system's LLM. A new tenant starts here unless a Super Admin has [chosen another default](./system-settings.md#llm) in System Settings. |
| **Set by a Super Admin** | The **Model** and **API key** fields appear on the tenant's page, and the Super Admin fills them in. |
| **Set by the tenant's Admin** | The tenant's Admins enter them under **Admin Settings**, in an **LLM** section that appears only for a tenant set to this option. Until they do, the tenant's agents do not run. |

Both fields work as they do in [System Settings](./system-settings.md#llm), and the API key is **write-only**. What an empty field means depends on who fills them in:

| Who sets the LLM | An empty field |
|---|---|
| **Set by a Super Admin** | Uses the system's value, so a tenant can change only the model and keep the system's key, or the reverse. |
| **Set by the tenant's Admin** | Nothing falls back to the system's LLM: the model and the tenant's own API key are both required, and saving one without the other is rejected with an error. Until both are set, the tenant's agents stop with an error, so the tenant's usage is never billed to the system's key. |

Under **Admin Settings**, the tenant's Admins choose how the **API key** is provided: **Enter value**, or **Use a secret** to pick one entry of the tenant's [secrets](./secrets.md), such as one kept in HashiCorp Vault. A secret is read each time an agent runs, so a key rotated there takes effect without saving again. If it cannot be read, the agent stops with an error rather than falling back to the system's key. A Super Admin always enters the key directly: a key the system pays for never goes into a tenant's secrets, which the tenant's own MCP servers could use.

What was entered stays when you switch options, but it applies only while one of the last two is chosen. The exception is choosing **Set by the tenant's Admin**: it clears the model, the API key and a chosen secret, so the tenant's Admins start from empty fields rather than what a Super Admin entered.

## Your own account {#your-own-account}

Click the profile button in the app bar and choose **Profile** to review your own account. The page opens with an identity card — a banner, your avatar across its lower edge, your display name as the heading, and your `@username`, roles and status pills beside it — followed by two read-only cards, a **Preferences** card, a **Password** card, a **Two-factor authentication** card and a **Personal Access Tokens (PAT)** card:

| Card | Shows |
|---|---|
| **Account** | Username, email, first and last name |
| **Access** | Roles, Roles from Groups, and Groups |
| **Preferences** | The [language](#language) the screens are shown in |
| **Password** | The form for [changing your password](#password) |
| **Two-factor authentication** | Whether you sign in with a code too, and the switch to [turn it on or off](#two-factor-authentication) |
| **Personal Access Tokens (PAT)** | Your [tokens](./personal-access-tokens.md) for programs calling the API, with **Issue token** while your tenant [lets members issue their own](./personal-access-tokens.md#letting-members-issue-their-own) |

**Account** and **Access** are read-only: changing those attributes requires the `admin` role and the admin user detail page. The things you can edit yourself are your language, your password, two-factor authentication, your personal access tokens, and your avatar, which you edit by clicking it.

### Language {#language}

A2Flow's screens come in English, 日本語, Español, 简体中文, 한국어 and Français. Each language is listed under its own name, so you can find yours whatever the screen is showing.

1. Open **Profile** from the profile button in the app bar.
2. In the **Preferences** card, choose a **Language**. The screen switches at once and stays in that language on every browser you sign in to.

Choosing **Follow browser language**, the default, leaves the choice to your browser's language settings. A browser set to none of these languages gets English.

| Situation | Language shown |
|---|---|
| Signed in, with a language chosen | That language |
| Signed in, following the browser | The browser's, else English |
| The sign-in page | The last language used in this browser, else the browser's |
| Acting as another user ([impersonation](../concepts/impersonation.md)) | Your own, so you can read the screen. The **Language** control is disabled |

The language covers what A2Flow itself says: screen text, messages and validation errors, and the wording of its own notifications. These stay as they were written:

- Anything people or agents wrote: names, descriptions, approval titles, chat replies. The agent answers in the language of the conversation, not the language set here.
- The technical reason attached to some errors, shown in English after the translated message.
- [Notification emails](./notifications.md#email-delivery), which are in English.

### Password {#password}

1. Open **Profile** from the profile button in the app bar.
2. In the **Password** card, enter your **Current password**, then a **New password** of 12 to 72 characters, and the same again in **Confirm new password**.
3. Click **Change password**.

The browser you changed it in stays signed in; every other browser signed in as you is signed out. The change is rejected with an error when the current password is wrong, which also counts as a [failed sign-in](#failed-sign-ins), or when the new password is the same as the current one.

The card is not shown for an account that signs in only through [single sign-on](./single-sign-on.md), which has no password. It is disabled while acting as another user.

#### A password set by an admin {#password-set-by-an-admin}

When an admin creates your account or sets a new password for you, you must replace it with one only you know before you can do anything else:

```mermaid
flowchart LR
  A[An admin creates your account<br/>or sets a new password] --> B[You sign in]
  B --> C[Change your password screen]
  C -- Change password --> D[The page you were heading for]
  C -- Log out --> E[Signed out]
```

The **Change your password** screen has the same three fields as the **Password** card. No other screen opens until the password is changed.

These accounts are never asked:

- `root` and the seeded `admin`, set up when A2Flow first starts — see [Seeded users](../operations/configuration.md#seeded-users)
- Accounts created by [signing up](../getting-started/sign-up.md)
- An admin who sets their own password on the **Users** detail page

### Avatars

Every user has an avatar, shown on the profile button and in the admin user list and detail page. By default it is generated from the user's tenant and username, so no image is stored and the same username in two tenants gets two distinct faces.

Clicking the avatar on your Profile page opens a dialog with two ways to change it:

- **Upload** a custom image — PNG, JPEG, WebP or GIF, up to 2 MB. Uploading commits immediately and closes the dialog. Removing it falls back to the generated avatar.
- **Customize** the generated avatar by editing the color palette it is drawn from. The palette is the dialog's only unsaved state: **Reset to default** rewinds the swatches, **Save** commits them, and closing the dialog discards anything unsaved.

| Precedence | Used when |
|---|---|
| 1. Uploaded image | An image has been uploaded |
| 2. Generated avatar, custom palette | A palette has been saved |
| 3. Generated avatar, default palette | Neither |

The seed still decides which colors land where, so users stay visually distinct even on a shared palette. A palette identical to the default is stored as no palette at all, so resetting and saving really clears it. Avatar editing is self-service only — the admin user detail page shows the avatar read-only.

## User Groups {#user-groups}

Open **User Groups** in the admin sidebar to manage groups — named bundles of users that grant their roles to every member. A group belongs to exactly one tenant, and its name is unique within it.

| Field | Notes |
|---|---|
| **Name** | Unique within the tenant. |
| **Description** | Free text. |
| **Roles granted** | Held by every member on top of their own grants. |
| **Members** | The accounts in the group. |
| **IdP group** | Optional. Ties the group to a group at the tenant's identity provider — see [Single sign-on](./single-sign-on.md#groups-and-roles). The members of such a group are managed by the IdP and cannot be edited by hand: **Members** is read-only and says "Managed by your IdP". |
| **Tags** | Labels for classifying groups, shared with the other taggable sections. An access-control tag here grants every member access to the records carrying it. |

**Roles granted** uses the same picker as the Users pages, minus **Super Admin** — a group can never grant it, and the option is hidden from everyone, Super Admins included. Since a Super Admin belongs to no tenant, one can never be a member either.

**Tags** are the same tenant-wide vocabulary secrets and the other taggable registries share. The create form and detail page carry a **Tags** picker, and the list has a filterable **Tags** column — see [Tags](./tags.md). A group is also where access is granted: attaching an [access-control tag](./tags.md#access-control-tags) to a group lets its members see the records that carry the tag, and an admin may attach such a tag to a group without holding it themselves.

**Members** show as removable chips; **Select members…** opens a paged, filterable table of the tenant's users. Platform-scoped accounts are omitted, because they belong to no tenant. Supplying members replaces the membership wholesale; leaving the field untouched on an edit keeps it as it is. The same membership is editable from each [user's](./users-and-groups.md#users) side.

Nothing is copied onto the user record, so changing a group's roles or membership takes effect for everyone affected on their very next request. **Deleting** a group leaves the accounts alone but takes away the roles it was granting them.

Writing to this section requires the `admin` role. Reads stay open, so a viewer without it still sees the list and a read-only detail page.

## Tenants {#tenants}

Open **Tenants** in the admin sidebar to manage tenants — the top-level organizational boundary for multi-tenancy. What that boundary means for everything else, and how a Super Admin picks a tenant to act as, is covered under [Tenants](../concepts/tenants.md); this section is about the records themselves.

Unlike every other admin section, this one is **Super Admin only** (a tenant's own admin changes its sign-in lockout and its own Vault under **Admin Settings** instead, along with its [single sign-on](./single-sign-on.md) and, if a Super Admin hands it over, its LLM). It is hidden from the sidebar and the welcome page for every other role, and writes from anyone else are refused.

| Field | Notes |
|---|---|
| **Display Name** | The human-readable label. Unique. |
| **Name** | A URL-safe identifier, lowercase kebab-case. Unique, and not editable after creation. |
| **Enabled** | Clear it to deactivate a tenant without deleting it: its users can no longer sign in, and anyone already signed in is signed out on their next request. |
| **Failed Sign-ins Before Lockout** / **Lockout Minutes** | How failed sign-ins lock the tenant's accounts — see [Failed sign-ins](#failed-sign-ins). |
| **Who sets the LLM** | Whether the tenant uses the system's LLM or one entered by a Super Admin or by the tenant's Admin — see [The tenant's LLM](#tenant-llm). |
| **Log in to the global Vault** | Tick it to register the tenant's credential for the global Vault — see below. |

### The global Vault credential {#global-vault-credential}

A tenant without a Vault of its own reads the [global Vault](./system-settings.md#global-vault) with a credential that belongs to the tenant alone. Only a Super Admin registers it, on the tenant's detail page; the tenant's own admin never sees it.

| Field | Notes |
|---|---|
| **Log in to the global Vault** | Shows the fields below. Clear it and save to delete the stored credential. |
| **Vault Auth Method** | **Token** or **AppRole**, as for a [tenant's own Vault](#tenant-vault). |
| **Vault Role ID** / **AppRole Mount** | AppRole only. The mount defaults to `approle`. |
| **Vault Token** / **Vault Secret ID** | Write-only, like every other Vault credential. Switching the auth method requires entering a new one. |

Issue the credential in Vault with a policy that allows reading only this tenant's data. That policy is what keeps tenants apart on the global Vault: a secret may name any **Vault Mount** and **Vault Path**, and Vault refuses the read if the tenant's credential does not cover it.

A **Default** tenant is seeded on first startup and holds the initial seeded `admin` user. A tenant cannot be deleted while any user is still assigned to it — reassign or delete those accounts first.
