# Stripe Readiness - 2026-12-13

Status: NOT submission-ready. No public Stripe checkout has been verified.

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

`python -m pytest -q`: 150 passed (7.41 seconds).

`node --check deploy/hackathon/workspace_web/app.js`: passed from repository root.

The installed SDK exposes `client.v1.billing_portal.sessions.create`.
Stripe API calls are mocked in these automated tests: this is not evidence of hosted payment success.
Browser visual verification was blocked because local browser access was unavailable.

## Deployment verification update

A separate service `aayu-stripe-demo` was deployed to the existing billed project
`billing-dashboard-505116`, region `asia-south1`, using gowtham@texmed.us.
Revision: `aayu-stripe-demo-00001-6th`. Existing services were not replaced.
URL: https://aayu-stripe-demo-412542191970.asia-south1.run.app/workspace/
Authenticated checks returned 200 for the workspace and Stripe status.
Stripe status correctly reports `ready: false`; payment remains disabled.
Anonymous access returns 403. An allUsers invoker binding was rejected by the
organization policy (permitted-customer restriction); this policy was not bypassed.
Cloud SQL Admin API was enabled and its instance list was empty.
No new database instance was created. Public webhook delivery is therefore also blocked.

## Separate Aayu project billing blocker

Authenticated account: gowtham@texmed.us.
Project: aayu-make-it-count-20261213.
Billing is disabled. Linking the visible billing account fails with permission
`billing.resourceAssociations.create`. No unrelated project/service was changed.
An authorized billing administrator must link billing or grant Billing Account User.

## Configuration and hosted acceptance still required

- Durable PostgreSQL, verified Firebase authentication and managed secrets.
- Sandbox webhook endpoint and exact matching signing secret.
- Portal configuration, appropriate restricted key permission, and verified portal settings.
- AI provider credentials, supported model availability and approved usage budgets.
- Hosted test-card checkout, signed webhook delivery, same-account unlock, cross-account denial.
- Real portal session, payment-method update, cancellation, renewal and failed-payment recovery.
- Desktop/mobile visual checks and network/console checks.

## Not yet implemented from the broader brief

Stable Stripe Product/Price catalogue, annual plans, upgrades and proration previews,
scheduled downgrades, Stripe Entitlements, durable webhook inbox/worker, event diagnostics,
periodic reconciliation, operation-level AI usage reservations/recovery, metered overages,
coach subscription offers/revenue analytics, Connect payouts, refund workflows, supported
international pricing/settlement evidence, Test Clock lifecycle evidence, and submission video.
Do not advertise these as working. Human-coach tiers remain unavailable and live money is disabled.

## Acceptance sequence

Unblock billing, provision managed storage/auth/secrets, deploy a separate service with
bounded scaling, configure the final HTTPS webhook, run hosted acceptance tests, verify
provider operations and quotas, capture evidence, then review submission readiness.
Do not replace verified identities, durable storage or signature checks with demo shortcuts.
