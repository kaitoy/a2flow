---
title: Personal Access Tokens (PAT)
sidebar_position: 4
---

# Personal Access Tokens (PAT)

A **Personal Access Token (PAT)** lets a program — a CI job, a script, another system — call A2Flow's API as one user, without signing in. The program sends the token in the `X-A2FLOW-ACCESS-TOKEN` header of each request. The API itself is described under **API Docs** at the bottom of the admin sidebar.

## What a token may do {#what-a-token-may-do}

A request made with a token goes through only if all three of these allow it:

| Check | Decided by |
|---|---|
| **Scopes** | The token. For each resource, **None**, **Read** or **Write**. **Write** includes **Read**; a resource left at **None** is refused. |
| **Roles** | The token's user, through their own roles and their groups' roles — see [Roles and authorization](../concepts/authorization.md). A token never does more than its user could. |
| **Access-control tags** | The token's user's groups. A record behind an [access-control tag](./tags.md#access-control-tags) the user's groups do not carry is not found. |

```mermaid
flowchart LR
  R[Request with a token] --> S{In the token's scopes?}
  S -- no --> X[Refused]
  S -- yes --> U{Allowed for the user's roles?}
  U -- no --> X
  U -- yes --> T[Runs as the user,<br/>seeing what their groups' tags let them see]
```

**Read** covers requests that only fetch; **Write** covers everything else. A few lookups are sent as a change rather than a fetch, and so need **Write** — resolving user names, for example. A token can never manage tokens and cannot open its user's profile, sign-in or impersonation settings: those stay with a signed-in browser.

Anything the token creates or changes is recorded as done by its user.

## Who issues tokens {#who-issues-tokens}

| Who | Where | Whose tokens |
|---|---|---|
| An `admin` | The **Personal Access Tokens (PAT)** section of a user's detail page under **Users** | Any user of the tenant except another Admin, which only a Super Admin may issue a token to — a token acts as its user, so this is the same rule as [impersonation](../concepts/impersonation.md) |
| An `admin` | **Personal Access Tokens** in the admin sidebar | Lists and revokes every token of the tenant |
| Any user | The **Personal Access Tokens (PAT)** card on **Profile** | Their own — issuing only while the tenant [allows it](#letting-members-issue-their-own) |

A user who still has to change a password an admin set can issue and use tokens too.

## Issuing a token {#issuing-a-token}

1. Open the user's detail page under **Users**, or **Profile** for your own token.
2. In the **Personal Access Tokens (PAT)** section, click **Issue token**.
3. Fill in the dialog:

   | Field | Notes |
   |---|---|
   | **Name** | What the token is for, such as the job that uses it. |
   | **Expires** | The last day the token works. Check **No expiration** for a token that never expires. |
   | **Scopes** | One row per resource, named as it appears in the API: choose **None**, **Read** or **Write**. At least one must be granted. |

4. Click **Issue token**.
5. Copy the token from the dialog that opens. **It is shown this once and never again.** If it is lost, revoke it and issue a new one.

Every token starts with `a2fpat_`. The list shows that prefix and a few characters more, so you can tell tokens apart without the token itself, along with when each expires and when it was last used.

## Revoking a token {#revoking-a-token}

Click **Revoke** (✕) on the token's row and confirm. Programs using it stop working at once.

A token also stops working when:

- it reaches its expiry date;
- its user is disabled — it works again if the user is enabled again;
- its user is deleted — the token is deleted with them;
- its tenant is disabled.

## Letting members issue their own {#letting-members-issue-their-own}

By default only an admin issues tokens. To let every member of the tenant issue tokens for themselves from **Profile**:

1. Open **Admin Settings** in the admin sidebar (the `admin` role is required).
2. Check **Allow members to issue their own Personal Access Tokens (PAT)** and save.

A Super Admin finds the same checkbox on a tenant's detail page under **Tenants**. Clearing it again stops new tokens only: tokens members already issued keep working until they expire or are revoked.

:::caution

A token signs in without a password or a [two-factor authentication](./users-and-groups.md#two-factor-authentication) code. Give it only the scopes the program needs and an expiry date, and keep it in a secret store rather than in code.

:::

## Service accounts {#service-accounts}

A **service account** is a user that cannot sign in at all and acts only through tokens — a good owner for a token a program uses, since it is not tied to a person who might leave.

1. Open **Users** and click **+ Add user**.
2. Check **Service account**. The **Password** field disappears.
3. Fill in the rest and give the account the roles the program needs, directly or through [user groups](./users-and-groups.md#user-groups).
4. Save, then issue a token from the account's detail page.

A service account has no password and no two-factor authentication, cannot be a Super Admin, and carries a **Service account** badge on its detail page. Whether an account is a service account is set when it is created and cannot be changed. Single sign-on never links a person to a service account, even one with the same email.
