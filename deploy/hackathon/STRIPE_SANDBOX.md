# Aayu Plus: Stripe Sandbox

This integration is for the Make it Count demo. It never accepts a live Stripe key or live event. Free wellness tracking stays available when Stripe is absent. Pro and Max cannot be purchased because their human-coach services are not staffed.

## Configuration

Set these on the server, not in Flutter, `workspace_web`, Git, screenshots, or chat:

- `STRIPE_TEST_ENABLED=true`
- `STRIPE_SECRET_KEY=rk_test_...` (preferred restricted key) or `sk_test_...` from the event sandbox
- Optional `STRIPE_PORTAL_CONFIGURATION=bpc_...` from the same sandbox. Enable invoice history, payment method updates, and period-end cancellation. Keep plan and quantity changes disabled: only Plus is currently supported. The restricted key also needs the appropriate Customer Portal session write permission before this can work.
- `STRIPE_WEBHOOK_SECRET=whsec_...` for this endpoint
- `STRIPE_RETURN_ORIGIN=https://YOUR-APP-ORIGIN` (origin only, no path)
- `PREMIUM_LIMITS_APPROVED=true` after approving AI/voice usage budgets
- Existing Firebase sign-in configuration and durable `DATABASE_URL`

The signed webhook endpoint is `https://YOUR-APP-ORIGIN/api/v1/stripe/webhook`. Register these Stripe test events: `checkout.session.completed`, `checkout.session.async_payment_succeeded`, `checkout.session.expired`, `invoice.paid`, `customer.subscription.updated`, and `customer.subscription.deleted`. Use the signing secret for this exact endpoint. A local webhook endpoint needs a publicly reachable HTTPS tunnel; `localhost` is not reachable from Stripe.

The server creates an INR 999/month recurring Checkout Session for Plus. Clients must consent to recurring billing. The server checks the authenticated client, test mode, order ownership, amount, currency, subscription price and paid invoice before granting access. A return URL alone does not unlock Plus. Webhooks are signature-checked and re-read current state from Stripe to tolerate retries and reordered events. Stopping renewal preserves Plus until the paid period ends; tracking remains free.

The authenticated `/api/v1/stripe/billing` endpoint refreshes the subscription and returns only status, paid-through date, access state and portal availability. `/api/v1/stripe/portal` accepts no customer ID from the browser: it resolves the owning account's subscription and customer server-side and uses an explicitly configured portal configuration. Failed renewals do not extend the last verified paid period. Unpaid, paused, incomplete, expired and trialing states do not grant paid access; free trials are not sold by this implementation.

Also register `invoice.payment_failed` to reconcile failed renewals. Webhooks currently execute synchronously and return a retryable failure if reconciliation fails; a durable event inbox/worker and periodic reconciliation are still required for the broader implementation brief.

Only an opaque order ID is sent as Stripe metadata. No food logs, medical data, coach notes, or other wellness history are sent to Stripe. Never publish a Checkout URL, secret key, webhook secret, or client data in a demo repository.

## Verification

Run `../../.venv/bin/python -m pytest -q` from `deploy/hackathon`. Before calling the public demo payment-ready, verify a hosted test-card checkout, signed webhook delivery, activated Plus on the same signed-in client, duplicate webhook delivery, renewal, cancellation, and cross-account denial against the deployed service. Check `GET /api/v1/stripe/status`: `ready` must be true before checkout is offered. An unconfigured app should show free tracking and disabled checkout, not a fake payment success.

The repository contains no credentials. Deployment requires an authorized Cloud project, durable PostgreSQL, and server-side secret storage. A local synthetic-account demo does not prove a hosted Stripe payment.
