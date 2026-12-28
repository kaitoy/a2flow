---
title: Signing up
sidebar_position: 6
---

# Signing up

When the deployment allows it, anyone can create a tenant of their own from the sign-in page and start using A2Flow as its Admin. No Super Admin has to create the tenant or the account first. Sign-up is off until the operator turns it on — see [Sign-up](../operations/configuration.md#sign-up) in the configuration reference. The sign-in page offers **Create an account** only while the deployment still has room for another tenant — see [The tenant limit](../guides/system-settings.md#tenant-limit).

## Creating your account {#creating-your-account}

```mermaid
sequenceDiagram
    actor You
    participant A2Flow
    participant Mailbox as Your mailbox
    You->>A2Flow: Fill in the sign-up form
    A2Flow->>Mailbox: Confirmation email with a link
    You->>A2Flow: Open the link, choose Complete sign-up
    A2Flow-->>You: Tenant created, with you as its Admin
```

1. Open A2Flow at its main address, not at a tenant's own address, and choose **Create an account** under the sign-in form.
2. Fill in **Email**, **Username**, **First Name**, **Last Name** and **Password**, complete the CAPTCHA if the deployment requires one (see [Sign-up CAPTCHA](../guides/system-settings.md#captcha)), then choose **Create account**. The **Check your email** screen appears. Nothing has been created yet.
3. Open the link in the email A2Flow sent you. The **Finish signing up** screen opens; choose **Complete sign-up**.
4. The **Welcome to A2Flow** screen shows your new **Tenant**, your **Username** and, when the deployment gives each tenant an address of its own, the **Tenant address**. Write them down: you need them to sign in again.
5. Choose **Sign in**. Your tenant's address opens; enter your **Username** and **Password** there to sign in as the tenant's **Admin**. When the screen shows no **Tenant address**, the button is **Continue** instead, and you are signed in right away.

| Item | Rule |
|---|---|
| **Username** | 3 to 64 letters, digits, dots, hyphens or underscores. An email address is not accepted |
| **Password** | 12 to 72 characters |
| The link | Works once, within 24 hours of being sent. It can be opened in any browser |
| Another email | One address gets at most one confirmation email a minute |

## If the link does not work {#link-problems}

| What you see | What to do |
|---|---|
| No email arrives | Check your spam folder. After a minute, fill in the form again to get a new email |
| "This sign-up link is invalid or has expired" | The link was already used or is older than 24 hours. Fill in the form again |
| "The maximum number of tenants has been reached" | The deployment is full. Ask the operator to raise the limit under **Maximum Number of Tenants** in System Settings; the link keeps working until it expires |
| "This link is incomplete" | Your mail program cut the link short. Copy the whole link from the email into the browser |

## Your new tenant {#your-new-tenant}

A2Flow names the tenant after your username, followed by six random characters: the username `Jane.Doe` gets a tenant such as `jane-doe-3fa9c1`. You are its only user, with the **Admin** role, so you can add the rest of your team under [Users](../guides/users-and-groups.md#users) and connect your company's sign-in under [Single sign-on](../guides/single-sign-on.md). Until you set an LLM of the tenant's own, its agents use the system's — see [The tenant's LLM](../guides/users-and-groups.md#tenant-llm).

## Signing in again {#signing-in-again}

If the welcome screen showed a **Tenant address**, open it and enter your **Username** and **Password**; the tenant is filled in for you — see [At your tenant's address](../guides/single-sign-on.md#tenant-address). You can always sign in at the main address too: enter your **Username**, the **Tenant** from the welcome screen, and your **Password**.

If you turn on [two-factor authentication](../guides/users-and-groups.md#two-factor-authentication), signing in also asks for a code from your authenticator app.
