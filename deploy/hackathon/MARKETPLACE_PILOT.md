# Coach marketplace pilot

This release supports adult-player discovery and enquiries for tennis, gym and
fitness, chess, basketball and football. Coaches with an active coach account
can publish one listing per discipline, set a session length and rate, and
reply to enquiries. A player's enquiry snapshots the quoted rate, currency,
zero pilot platform fee, and proposed payment provider. Changing the listing
later does not silently change an earlier quote.

An enquiry is not a booking. There is no marketplace checkout, funds held,
settlement, or coach payout in this release. The API always reports
`payment_status=not_collected` and `payout_status=not_started`. The existing
Stripe subscription checkout is for Aayu plans and must not be used to collect
or imply coach-session payments. No coach bank details are stored here.

## Provider policy

- India-based coach: Razorpay, INR.
- Coaches in the listed supported countries outside India: Stripe, with the
  country-specific quote currency.
- Unsupported country/provider combinations are rejected by the API.
- Provider selection is a proposed route, not proof that the platform or coach
  has been approved to process marketplace payments in that country.

Before accepting real coaching payments, obtain provider approval for the
marketplace model, complete coach onboarding and identity checks, agree a
written fee and cancellation policy, implement provider-owned connected or
linked accounts, and test charge, refund, dispute, transfer, settlement and
reconciliation webhooks. Display provider-confirmed payout status; never infer
bank credit from a successful customer charge. Keep platform fees visible and
never reduce an already accepted coach quote without consent.

Stripe Connect capabilities vary by account and country. Stripe describes
India as invite-only and lists restrictions on some Connect charge and
transfer models. Razorpay Route likewise requires an eligible linked-account
setup. Validate the actual accounts before enabling either provider.

## Scope and safety

Profiles and credentials are coach-listed, not independently verified. Session
requests are limited to clients who have confirmed they are adults. Clients
can close their enquiries and account deletion removes them. Future launch
work includes coach credential review, availability, venue agreements,
reporting and blocking, and a separate minor/guardian policy.
