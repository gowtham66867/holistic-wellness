# Stripe Readiness - 2026-12-13

Status: Public Stripe sandbox checkout works. Full paid lifecycle and AI/voice are not yet verified.

## Implemented and locally tested

- Test-only recurring Plus checkout, idempotent order creation, signed webhook reconciliation.
- Ownership, amount, currency, price, interval and paid-invoice validation before access.
- Period-end cancellation; duplicate webhook handling without extending access twice.
- Customer-owned billing summary and optional Customer Portal session creation.
- Restricted test key support; live and malformed keys fail closed.
- Failed renewal cannot extend the verified paid period. Unpaid/paused/incomplete/trialing states cannot retain paid access after reconciliation.
- Billing UI status, paid-through date, renewal state and guarded portal action.

## Test evidence

From deploy/hackathon with the project virtual environment:

`python -m pytest -q`: 151 passed (6.42 seconds).

`node --check deploy/hackathon/workspace_web/app.js`: passed from repository root.

The installed SDK exposes `client.v1.billing_portal.sessions.create`.
Automated unit tests mock Stripe. A separate public smoke test below uses the real Stripe test API.
Browser visual verification was blocked because local browser access was unavailable.

## Deployment verification update

A separate service `aayu-stripe-demo` was deployed to the existing billed project
`billing-dashboard-505116`, region `asia-south1`, using gowtham@texmed.us.
The dedicated service is deployed independently; existing services were not replaced.
URL: https://aayu-stripe-demo-412542191970.asia-south1.run.app/workspace/
Public workspace returns 200. Stripe status reports `ready: true` in test mode.
Anonymous billing returns 401. Public Cloud Run access uses the supported
`--no-invoker-iam-check` service setting; no organization policy was changed.
Dedicated PostgreSQL 16 instance `aayu-stripe-db` is RUNNABLE with daily backups.
Runtime uses a dedicated service account and Secret Manager. Firebase email/password
sign-in is enabled; only verified emails can access checkout.

An automated synthetic user was rejected while unverified (401), then accepted
after test-only admin verification. It received account 200, billing 404 (no
subscription), and checkout 200. Stripe retrieved the resulting open `cs_test_`
hosted session and confirmed `livemode: false`. The synthetic Firebase user was
removed afterward. Invalid webhook signature returned 400; a locally signed
non-billing test event returned 200. Stripe has an enabled sandbox endpoint and
Customer Portal configuration. No real card payment or customer renewal was made.
The final deployed revision is `aayu-stripe-demo-00004-fb4`. Public config reports
`checkout_provider: stripe_test` and `checkout: true`. A sandbox portal session
opened with a temporary test customer and the expected `billing.stripe.com` URL;
that temporary customer was then removed. No test-card purchase has been completed.

## Separate Aayu project billing blocker

Authenticated account: gowtham@texmed.us.
Project: aayu-make-it-count-20261213.
Billing is disabled. Linking the visible billing account fails with permission
`billing.resourceAssociations.create`. No unrelated project/service was changed.
An authorized billing administrator must link billing or grant Billing Account User.

## Hosted acceptance still required

- Complete a hosted test-card checkout and observe Stripe-delivered signed webhook,
  same-account unlock and cross-account denial on the deployed service.
- Real portal session, payment-method update, cancellation, renewal and failed-payment recovery.
- Connect and test AI/voice providers before describing those benefits as available.
- Replace the full-access sandbox runtime key with an appropriately restricted key
  that supports Checkout, subscription reads and Portal session creation.
- Desktop/mobile visual checks and network/console checks.

## Not yet implemented from the broader brief

Stable Stripe Product/Price catalogue, annual plans, upgrades and proration previews,
scheduled downgrades, Stripe Entitlements, durable webhook inbox/worker, event diagnostics,
periodic reconciliation, operation-level AI usage reservations/recovery, metered overages,
coach subscription offers/revenue analytics, Connect payouts, refund workflows, supported
international pricing/settlement evidence, Test Clock lifecycle evidence, and submission video.
Do not advertise these as working. Human-coach tiers remain unavailable and live money is disabled.

## Acceptance sequence

Run hosted acceptance tests, verify provider operations and quotas, capture evidence,
then review submission readiness.
Do not replace verified identities, durable storage or signature checks with demo shortcuts.
