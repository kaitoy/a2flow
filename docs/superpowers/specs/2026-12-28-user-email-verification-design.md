# Email Verification for Admin-Registered Users: Design

Date: 2026-12-28
Status: Approved

## Intent

Sign-up proves that a person controls their address, and SSO relies on the identity provider. A user an admin registers has only a checkbox an admin ticks by hand. Mail the user a link, and mark the address verified when they use it.

## Behavior

- **When mail goes out:** on creating a user, and on changing a user's email address, if the user ends up unverified. For anyone else still unverified, the user's detail page has a **Send verification email** button.
- **Changing the address** clears **Email verified**, unless the same request sets it to true. The edit form unticks the box when the address is edited, and submits the flag only when it or the address changed, so a stale form never undoes a verification.
- **The link** is `<APP_BASE_URL>/verify-email#<token>`, valid for 24 hours. The page needs no session and verifies only on a button press, so a mail scanner cannot do it. A link stops working once the user's address changes or the user is deleted. Using it twice is harmless.
- **The checkbox stays.** An admin who ticks it vouches for the address, and no mail is sent.
- **No mail** goes to a service account, to an account with no tenant (a super admin: every queued message belongs to a tenant), or while `APP_BASE_URL` or email delivery is not configured.
- **Mail goes through the outbound email queue**, so a relay that is down delays the mail instead of failing the request, and Audit Logs → Emails shows its status. The create and update responses say whether a mail was queued.
- **Unverified users can still sign in.** Only notification email is withheld, as today.

## Approaches

| | Approach | Trade-off |
|---|---|---|
| **Chosen** | Encrypted token (user id, address, purpose) under the master key, using the existing `SecretCipher` with a TTL | No table and no migration. A single link cannot be revoked, except by changing the address |
| | Table of token hashes, like `pending_signups` | Revocable and single-use, which this does not need. Costs a table, a migration, and pruning |

## Calls made while writing this up

- Admins can read queued messages, the link included. That gives them nothing new: they can already tick the checkbox.
- The token's trailing `=` padding is stripped, because some mail clients leave it out of the link.
- The mail is in English, like the sign-up mail.

## Non-Goals

Blocking sign-in until verified, invitations or letting the user choose a first password by link, users editing their own address, and rate limiting the button (it is admin-only).
