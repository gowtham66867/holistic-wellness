# Aayu Plus: Stripe Sandbox

This integration is for the Make it Count demo. It never accepts a live Stripe key or live event. Free wellness tracking stays available when Stripe is absent. Pro and Max cannot be purchased because their human-coach services are not staffed.

## Configuration

Set these on the server, not in Flutter, `workspace_web`, Git, screenshots, or chat:

- `STRIPE_TEST_ENABLED=true`
- `STRIPE_SECRET_KEY=sk_test_...` from the event sandbox
- `STRIPE_WEBHOOK_SECRET=whsec_...` for this endpoint
- `STRIPE_RETURN_ORIGIN=https://YOUR-APP-ORIGIN` (origin only, no path)
- `PREMIUM_LIMITS_APPROVED=true` after approving AI/voice usage budgets
- Existing Firebase sign-in configuration and durable `DATABASE_URL`

The signed webhook endpoint is `https://YOUR-APP-ORIGIN/api/v1/stripe/webhook`. Register these Stripe test events: `checkout.session.completed`, `checkout.session.async_payment_succeeded`, `checkout.session.expired`, `invoice.paid`, `customer.subscription.updated`, and `customer.subscription.deleted`. Use the signing secret for this exact endpoint. A local webhook endpoint needs a publicly reachable HTTPS tunnel; `localhost` is not reachable from Stripe.

The server creates an INR 999/month recurring Checkout Session for Plus. Clients must consent to recurring billing. The server checks the authenticated client, test mode, order ownership, amount, currency, subscription price and paid invoice before granting access. A return URL alone does not unlock Plus. Webhooks are signature-checked and re-read current state from Stripe to tolerate retries and reordered events. Stopping renewal preserves Plus until the paid period ends; tracking remains free.

Only an opaque order ID is sent as Stripe metadata. No food logs, medical data, coach notes, or other wellness history are sent to Stripe. Never publish a Checkout URL, secret key, webhook secret, or client data in a demo repository.

## Verification

Run `../../.venv/bin/python -m pytest -q` from `deploy/hackathon`. Before calling the public demo payment-ready, verify a hosted test-card checkout, signed webhook delivery, activated Plus on the same signed-in client, duplicate webhook delivery, renewal, cancellation, and cross-account denial against the deployed service. Check `GET /api/v1/stripe/status`: `ready` must be true before checkout is offered. An unconfigured app should show free tracking and disabled checkout, not a fake payment success.

The repository contains no credentials. Deployment requires an authorized Cloud project, durable PostgreSQL, and server-side secret storage. A local synthetic-account demo does not prove a hosted Stripe payment.
