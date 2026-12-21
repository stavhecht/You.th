# Sign-in on Amazon Cognito

Status: design, 2026-12-21. Branch `cognito-auth`, stacked on `serverless-app-version` (PR #59).

## Why

The owner wants to stop owning password security. Today the app stores Argon2id hashes, signs
its own JWTs, mails its own reset and verification links, verifies Google ID tokens itself and
rate-limits every one of those endpoints. Cognito takes all of that over, adds two-step sign-in
(2FA) without us building it, gives Google sign-in as a built-in identity provider, and is one
AWS service instead of a set of security code we maintain. At this size it costs $0 (Essentials
tier, 10,000 monthly active users free; authenticator-app 2FA has no per-use charge).

## Goals

- No password, password hash, reset token or verification token is ever handled by our code.
- Two user pools: **`reviewers`** (the editorial desk) and **`users`** (readers).
- Readers sign in in **the same popup as today**: email and password, Google, and a 2FA code
  step when they have 2FA on. Reviewers sign in on **the same `/review` page as today**, email
  and password plus a 2FA code.
- Cognito everywhere: AWS, the local docker setup and CI. The password code is deleted, not
  kept for local use.

## Non-goals

- Migrating accounts. Nothing is deployed; dev accounts are re-created in Cognito.
- Cognito's hosted pages (Managed Login). Chosen against: the owner wants the app's own forms.
- Text-message 2FA (billed per message) and email-code 2FA (weaker than an app).
- Roles beyond "is in the reviewers pool". Admin and reviewer still do the same things.

## Anti-goals (a failure even if it works)

- A reader token accepted by the console, or a reviewer token by the reader API. The two-pool
  split must be checked on every request, as `typ` is today.
- Our code verifying Google tokens again, or any Lambda trigger re-implementing what Cognito
  does, unless a decision below asks for it.
- Backend tests or CI needing internet or an AWS account.
- Two sign-in systems kept alive side by side.

## Approaches considered

1. **Cognito's hosted pages (Managed Login).** The site redirects to a Cognito page that does
   sign-in, sign-up, reset, 2FA and Google. Deletes the most code. Rejected by the owner: the
   pages do not look like You.th and leave the popup.
2. **Our own forms over the Amplify Auth library.** *Chosen.* The popup, `/join` and `/review`
   stay ours; Amplify (`aws-amplify/auth`) talks to Cognito (SRP sign-in, sign-up, codes,
   TOTP). Google needs Cognito's OAuth endpoint, opened in a small window from the popup.
3. **Backend-held session (cookie).** Dropped: the site (Amplify Hosting) and the API (API
   Gateway) are different origins, and browsers increasingly block the cross-site cookie.

## Decided

### Pools

| | `reviewers` | `users` |
|---|---|---|
| Who | the editorial desk | readers |
| Sign-up | none; accounts created by an admin | open, from `/join` |
| Sign-in | email + password | email + password, or Google |
| 2FA | **required**, authenticator app (TOTP) | **optional**, authenticator app, set up on the account page |
| Google | no | yes (Cognito identity provider) |
| Tier | Essentials | Essentials |

Both pools: email is the username, email verified by a 6-digit code, password policy set in
Terraform, an app client with no secret (public SPA client), SRP and refresh-token flows only.

### What the reader sees

- **Popup, sign-in view:** email and password as now. If Cognito answers that a code is needed,
  the popup shows a code field (the next step, not a new page).
- **Google button:** opens a small window at Cognito's `/oauth2/authorize` with
  `identity_provider=Google`, which goes straight to Google's account chooser (no Cognito page).
  The window returns to a callback route on our site, finishes the sign-in, tells the popup
  and closes. Same look as today; the token now comes from Cognito, not Google.
- **Forgot password:** in the popup. Cognito emails a code; the reader types the code and a new
  password in the popup. The `/forgot-password` page goes.
- **Sign-up** stays on `/join` (it also collects interests). After the form, `/join` asks for
  the emailed code. The `/verify` page goes.
- **Account page (`/you`):** "Turn on two-step sign-in" shows a QR code to scan and asks for one
  code; "Change password" uses Amplify; "Delete account" (see below).

### What the reviewer sees

`/review` login form as now, then the code step. First sign-in of a new reviewer: Cognito makes
them set a password and set up the authenticator app, both shown in the same form. "Forgot your
password" on `/review` uses the same code flow as readers.

### Backend

- **Verifying a request.** The browser sends Cognito's **ID token** as the bearer (it carries
  `email`, `email_verified` and `name`, which the API needs; the access token does not). The
  API verifies it with PyJWT's `PyJWKClient` against the pool's JWKS (already a dependency, no
  new package): RS256 signature, `iss` is the pool's URL, `aud` is the pool's app client,
  `token_use` is `id`, not expired. Keys are cached per process.
- **Which pool** is decided by the route, as today: `require_reviewer` accepts only the
  `reviewers` pool's issuer and client, the reader dependencies only the `users` pool's. A
  token from the other pool fails at `iss`/`aud` before any lookup.
- **Our rows stay.** `users` and `readers` keep their ids, so `articles.reviewed_by`, folders,
  saves and interests are unchanged. Each gets `cognito_sub` (unique). `password_hash`,
  `readers.google_sub` and the reset/verify JWT types go. `readers.email_verified_at` is set
  from the token's `email_verified`.
- **A reader row is created on the first authenticated request** whose `sub` is unknown
  (`email`, `name` from the token). Topic suggestions still need `email_verified`.
- **A reviewer row is created by the admin script**, never from a token: `seed_admin` creates
  the Cognito user (`AdminCreateUser`, temporary password emailed by Cognito) and the `users`
  row with its `sub`. A valid `reviewers` token whose `sub` has no active row is refused.
- **Deleting a reader account:** `DELETE /readers/me` deletes our row (cascades to folders and
  saves) and then the Cognito user (`AdminDeleteUser`, the API's IAM role). The password
  re-check on delete is replaced by Cognito's: the page asks for the password and signs in
  again through Amplify first, so a stolen token alone cannot delete an account. A reader who
  signs in only with Google confirms through the Google window instead.
  `scripts/privacy_request.py --erase` does the same for a reader with no usable account.
- **Throttles.** The reviewer login, reader login, signup, password-reset and reviewer-reset
  throttles are deleted (Cognito rate-limits its own endpoints). The contact-form throttle and
  the illustration spend throttle stay, as does `throttle_state` on the serverless deployment.
- **Deleted:** `security/google.py`; password hashing, `equalise_timing`, reset, verify and
  token-issuing code in `security/auth.py`; the `/readers/login`, `/signup`, `/google`,
  `/password/*`, `/verify*` and console `/auth/login`, `/auth/password*` routes; the
  equal-time answer for forgot-password (`deps.answer_in_equal_time`); the reset and
  verification emails in `services/notify.py`. Sign-up now creates the Cognito user from the
  browser; the API only learns about the reader at their first request.
- **Signing out everywhere** after a password change: the browser calls Amplify's global sign
  out, which revokes refresh tokens. An ID token already issued stays valid until it expires,
  so the ID-token lifetime is set short (15 minutes for reviewers, 60 for readers) in
  Terraform. Today's `pwd` fingerprint goes.

### Configuration

New settings (every one also in the repo-root `.env.example`): `COGNITO_REGION`,
`COGNITO_REVIEWERS_POOL_ID`, `COGNITO_REVIEWERS_CLIENT_ID`, `COGNITO_USERS_POOL_ID`,
`COGNITO_USERS_CLIENT_ID`, `COGNITO_DOMAIN` (the users pool's OAuth domain, for Google). The
frontend gets the same as `VITE_COGNITO_*`. `GOOGLE_CLIENT_ID` moves from the app to Cognito's
Google identity provider (with its secret), in Terraform. `JWT_SECRET` goes.

### Infrastructure

Terraform creates both pools, their app clients, the users pool's domain and Google identity
provider, MFA settings, token lifetimes, and email: Cognito's own sender in development, Amazon
SES with the site's sender address in production (a variable; SES needs the address verified).
The same Terraform builds a **dev pair** of pools (`youth-dev-reviewers`, `youth-dev-users`)
for the local docker setup, which needs internet for sign-in only. The API's role gets
`cognito-idp:AdminDeleteUser` on the users pool. The site's content-security policy
(`frontend.tf` custom headers, `ops/Caddyfile`) adds Cognito's API host and the users pool's
domain to `connect-src`, and drops `accounts.google.com`, which the browser no longer loads.

### Tests

- **Backend and CI stay offline.** A test fixture makes an RSA key pair, serves its public half
  as the JWKS (the verifier's key source is injectable), and signs ID tokens for either pool.
  Every suite that signed in through our routes now sends such a token.
- Tests that must keep failing when broken: a `users` token refused by the console and the
  reverse; an expired token; a token for an unknown reviewer `sub`; a reader row created once
  on first use; account deletion removing our row and calling `AdminDeleteUser` (faked).
- **Browser tests (Playwright)** cannot sign in through real Cognito offline. They put a test
  token in the browser's storage in Amplify's format and run the backend against the test JWKS.
  The sign-in forms themselves are then checked by component tests with Amplify mocked.

### Documentation and legal pages

Update `backend/CLAUDE.md` (accounts, throttles), `app/services/CLAUDE.md` (accounts, Google),
`frontend/CLAUDE.md`, `backend/tests/CLAUDE.md` (the suites that changed), the root map, and the
privacy page: passwords and 2FA secrets are held by Amazon Cognito (AWS) as a processor, the
Google sign-in paragraph, and the security paragraph that names Argon2id.

## Left to the builder

- Amplify Auth's exact calls and how the Google window passes the result back (storage event or
  `postMessage`).
- The migration number on this branch (after `0002`), and dropping vs. keeping the old columns
  for one release (nothing is deployed: drop them).
- The password policy values (Cognito's default is acceptable).
- How the dev pools are separated in Terraform (a second module instance or a variable).

## Open

- **Google and password accounts with the same email.** Cognito treats a Google sign-in and an
  email-and-password account for the same address as two different users. Left alone, the
  second one breaks: `readers.email` is unique, so its row cannot be created. Either way needs
  the same small pre-sign-up Lambda trigger (about 30 lines, AWS's documented pattern), the one
  exception to "no Lambda triggers". To decide: **link** them into one account (what the app
  does today when Google owns the address) or **refuse** the second ("an account with this
  email already exists; sign in with your password" or "with Google").
