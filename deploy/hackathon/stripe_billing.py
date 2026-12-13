"""Sandbox-only Stripe subscriptions; no browser redirect can grant access."""

import os
import time
from urllib.parse import urlparse
from uuid import uuid4

import stripe
from fastapi import APIRouter, Depends, Header, HTTPException, Request
from sqlalchemy import Column, Float, String, Table, insert, select, update
from sqlalchemy.exc import IntegrityError

from platform_auth import current_actor
from premium_api import CheckoutInput, blockers, limits_approved, store
from premium_store import accounts, metadata, orders
from plans import PLANS

router = APIRouter(prefix="/api/v1/stripe")
links = Table("stripe_subscription_links", metadata,
    Column("subscription", String(128), primary_key=True),
    Column("order_id", String(64), unique=True, nullable=False),
    Column("paid_until", Float, nullable=False, default=0))


def plain(value):
    return value if isinstance(value, dict) else value.to_dict()


def origin():
    value = os.getenv("STRIPE_RETURN_ORIGIN", "").rstrip("/")
    url = urlparse(value)
    if (url.scheme != "https" and not (url.scheme == "http" and
            url.hostname in {"localhost", "127.0.0.1"} and not os.getenv("K_SERVICE"))):
        raise ValueError("A trusted return origin is required")
    if not url.netloc or url.path or url.query or url.fragment or url.username:
        raise ValueError("Invalid return origin")
    return value


def provider():
    key = os.getenv("STRIPE_SECRET_KEY", "")
    if (os.getenv("STRIPE_TEST_ENABLED") != "true" or
            not key.startswith(("sk_test_", "rk_test_")) or
            not os.getenv("STRIPE_WEBHOOK_SECRET", "").startswith("whsec_") or
            not limits_approved()):
        raise HTTPException(503, "Stripe Sandbox is not configured. Tracking remains free.")
    try:
        origin()
    except ValueError:
        raise HTTPException(503, "Stripe return address is not configured") from None
    return stripe.StripeClient(key, max_network_retries=1)


@router.get("/status")
def status():
    try:
        provider()
        ready = not blockers()
    except HTTPException:
        ready = False
    return {"ready": ready, "environment": "test", "plan": "plus",
            "amount": 99900, "currency": "inr", "interval": "month",
            "webhook_path": "/api/v1/stripe/webhook"}


def client_only(actor):
    if actor.role != "client":
        raise HTTPException(403, "Subscriptions belong to client accounts")


def owned_subscription(actor):
    client_only(actor)
    db = store()
    with db.engine.connect() as conn:
        row = conn.execute(select(orders, links.c.subscription.label('stripe_subscription')).join(links, links.c.order_id == orders.c.id)
            .join(accounts, accounts.c.origin == orders.c.id)
            .where(orders.c.uid == actor.uid)).mappings().first()
    if row is None:
        raise HTTPException(404, "No Stripe subscription for your account")
    return {**dict(row), 'subscription': row['stripe_subscription']}


@router.get('/billing')
def billing_summary(actor=Depends(current_actor)):
    row = owned_subscription(actor)
    client = provider()
    try:
        sync_subscription(client, row['subscription'], row)
        sub = plain(client.v1.subscriptions.retrieve(row['subscription']))
        if sub.get('livemode') is not False:
            raise ValueError('Live subscription')
    except Exception:
        raise HTTPException(502, 'Billing status is unavailable; please retry') from None
    with store().engine.connect() as conn:
        end = conn.execute(select(links.c.paid_until).where(
            links.c.subscription == row['subscription'])).scalar_one()
    return {'environment': 'test', 'status': sub['status'],
        'active': store().active(actor.uid), 'paid_until': end,
        'cancel_at_period_end': bool(sub.get('cancel_at_period_end')),
        'portal_available': os.getenv('STRIPE_PORTAL_CONFIGURATION', '').startswith('bpc_'),
        'amount': 99900, 'currency': 'inr', 'interval': 'month'}


@router.post('/portal')
def portal(actor=Depends(current_actor)):
    row = owned_subscription(actor)
    configuration = os.getenv('STRIPE_PORTAL_CONFIGURATION', '')
    if not configuration.startswith('bpc_'):
        raise HTTPException(503, 'Customer portal is not configured')
    client = provider()
    try:
        sub = plain(client.v1.subscriptions.retrieve(row['subscription']))
        if (sub.get('livemode') is not False or
                sub.get('metadata', {}).get('wellness_order') != row['id'] or
                not isinstance(sub.get('customer'), str) or not sub['customer'].startswith('cus_')):
            raise ValueError('Customer ownership mismatch')
        session = plain(client.v1.billing_portal.sessions.create({
            'customer': sub['customer'], 'configuration': configuration,
            'return_url': origin() + '/workspace/#/plans'}))
        url = urlparse(session['url'])
        if url.scheme != 'https' or url.hostname != 'billing.stripe.com' or url.username:
            raise ValueError('Invalid portal destination')
    except Exception:
        raise HTTPException(502, 'Customer portal could not be opened; please retry') from None
    return {'url': session['url'], 'environment': 'test'}


@router.post("/checkout")
def checkout(payload: CheckoutInput, actor=Depends(current_actor)):
    client_only(actor)
    if payload.plan_id != "plus":
        raise HTTPException(409, "Only Plus is available; human-coach tiers are not staffed")
    client, db = provider(), store()
    if db.active(actor.uid):
        raise HTTPException(409, "You already have paid access. Manage the existing subscription.")
    try:
        row, created = db.begin_order(actor.uid, payload.idempotency_key,
                                     PLANS['plus']['amount_inr'], "ST_" + uuid4().hex)
    except ValueError:
        raise HTTPException(409, "Reconcile the existing checkout first") from None
    if not row['id'].startswith('ST_'):
        raise HTTPException(409, "An existing payment with another provider needs reconciliation")
    if row['state'] == 'pending':
        return {"url": row['token'], "session_id": row['subscription'], "environment": "test"}
    if row['state'] != 'creating':
        raise HTTPException(409, "Checkout already processed")
    # Stable provider idempotency also recovers a timed-out create request.
    try:
        session = client.v1.checkout.sessions.create({
            "mode": "subscription", "payment_method_types": ["card"],
            "line_items": [{"quantity": 1, "price_data": {
                "currency": "inr", "unit_amount": 99900,
                "recurring": {"interval": "month"},
                "product_data": {"name": "Aayu Plus - Sandbox", "description":
                    "Free tracking plus AI wellness tools. Test subscription; no medical care."}}}],
            "client_reference_id": row['id'],
            "subscription_data": {"metadata": {"wellness_order": row['id']}},
            "success_url": origin() + "/workspace/?stripe_session={CHECKOUT_SESSION_ID}#/plans",
            "cancel_url": origin() + "/workspace/?stripe_cancelled=1#/plans",
            "expires_at": int(row['created']) + 1800,
        }, options={"idempotency_key": row['id']})
        if (session.livemode or not session.id.startswith('cs_test_') or
                urlparse(session.url).hostname != 'checkout.stripe.com'):
            raise ValueError("Invalid checkout environment")
        db.attach(actor.uid, row['id'], session.id, session.url)
    except Exception:
        raise HTTPException(502, "Stripe checkout could not be confirmed. Retry to recover the same checkout.") from None
    return {"url": session.url, "session_id": session.id, "environment": "test"}


def sync_subscription(client, subscription_id, row, *, paid_session=False):
    sub = plain(client.v1.subscriptions.retrieve(subscription_id, {"expand": ["latest_invoice"]}))
    items = sub['items']['data']
    invoice = sub.get('latest_invoice')
    if (sub.get('livemode') is not False or sub.get('status') not in {
            'active', 'past_due', 'canceled', 'unpaid', 'paused', 'incomplete', 'incomplete_expired', 'trialing'} or
            sub.get('metadata', {}).get('wellness_order') != row['id'] or len(items) != 1):
        raise ValueError("Subscription mismatch")
    item = items[0]
    price = item['price']
    if (price['currency'] != 'inr' or price['unit_amount'] != 99900 or
            price['recurring']['interval'] != 'month' or price['recurring']['interval_count'] != 1 or
            item.get('quantity') != 1):
        raise ValueError("Price mismatch")
    if not isinstance(invoice, dict):
        invoice = invoice.to_dict_recursive() if hasattr(invoice, 'to_dict_recursive') else {}
    paid = (invoice.get('status') == 'paid' and invoice.get('amount_paid') == 99900 and
            invoice.get('currency') == 'inr')
    # Payment status is re-read from Stripe, not trusted from event ordering.
    if not paid and sub.get('status') not in {'canceled', 'unpaid', 'paused', 'incomplete', 'incomplete_expired', 'trialing'}:
        # A failed renewal cannot extend the previously verified paid period.
        return store().active(row['uid'])
    end = float(item.get('current_period_end') or sub.get('current_period_end') or 0)
    if sub.get('status') in {'canceled', 'unpaid', 'paused', 'incomplete', 'incomplete_expired', 'trialing'}:
        end = time.time()
    if not 0 < end <= time.time() + 370 * 86400:
        raise ValueError("Invalid subscription period")
    db = store()
    try:
        with db.engine.begin() as conn:
            conn.execute(insert(accounts).values(uid=row['uid'], expires=0, plan='free'))
    except IntegrityError:
        pass
    with db.engine.begin() as conn:
        locked = conn.execute(select(orders).where(orders.c.id == row['id']).with_for_update()).mappings().one()
        link = conn.execute(select(links).where(links.c.subscription == subscription_id)).mappings().first()
        if link is None:
            if not paid_session:
                return False
            conn.execute(insert(links).values(subscription=subscription_id, order_id=row['id'], paid_until=end))
        elif link['order_id'] != row['id']:
            raise ValueError("Subscription ownership mismatch")
        if locked['state'] not in {'pending', 'paid'}:
            return False
        account = conn.execute(select(accounts).where(accounts.c.uid == row['uid']).with_for_update()).mappings().one()
        if account['origin'] not in (None, row['id']) and account['expires'] > time.time():
            raise ValueError("Another subscription already owns access")
        conn.execute(update(links).where(links.c.subscription == subscription_id).values(paid_until=end))
        conn.execute(update(orders).where(orders.c.id == row['id']).values(state='paid', token=None, slot=None))
        conn.execute(update(accounts).where(accounts.c.uid == row['uid']).values(
            expires=end, plan='plus', origin=row['id']))
    return end > time.time()


def reconcile_session(session_id, uid=None):
    if not session_id.startswith('cs_test_') or len(session_id) > 128:
        raise HTTPException(400, "Invalid test session")
    db, client = store(), provider()
    with db.engine.connect() as conn:
        query = select(orders).where(orders.c.subscription == session_id, orders.c.id.like('ST_%'))
        if uid is not None:
            query = query.where(orders.c.uid == uid)
        row = conn.execute(query).mappings().first()
    if row is None:
        raise HTTPException(404, "Checkout not found for your account")
    session = plain(client.v1.checkout.sessions.retrieve(session_id))
    if session.get('livemode') is not False or session.get('client_reference_id') != row['id']:
        raise ValueError("Session mismatch")
    if session.get('status') == 'expired':
        db.cancel(row['uid'], row['id'])
        return {"active": False, "status": "expired"}
    if session.get('payment_status') != 'paid' or session.get('status') != 'complete':
        return {"active": False, "status": "awaiting_payment"}
    if session.get('amount_total') != 99900 or session.get('currency') != 'inr' or session.get('mode') != 'subscription':
        raise ValueError("Checkout amount mismatch")
    active = sync_subscription(client, session['subscription'], row, paid_session=True)
    return {"active": active, "status": "active" if active else "awaiting_payment", "plan": "plus" if active else "free"}


@router.post("/sessions/{session_id}/reconcile")
def reconcile(session_id: str, actor=Depends(current_actor)):
    client_only(actor)
    try:
        return reconcile_session(session_id, actor.uid)
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(502, "Payment verification is unavailable. Access has not been changed.") from None


@router.post("/cancel")
def cancel(actor=Depends(current_actor)):
    client_only(actor)
    db, client = store(), provider()
    with db.engine.connect() as conn:
        row = conn.execute(select(links.c.subscription).join(orders, links.c.order_id == orders.c.id)
            .join(accounts, accounts.c.origin == orders.c.id).where(orders.c.uid == actor.uid)).first()
    if row is None:
        raise HTTPException(404, "No Stripe subscription for your account")
    try:
        result = plain(client.v1.subscriptions.update(row.subscription, {"cancel_at_period_end": True}))
        if result.get('livemode') is not False or not result.get('cancel_at_period_end'):
            raise ValueError("Cancellation not confirmed")
    except Exception:
        raise HTTPException(502, "Cancellation could not be confirmed. Please retry.") from None
    return {"cancel_at_period_end": True, "notice": "Renewal stopped. Paid access remains until the paid period ends; tracking stays free."}


@router.post("/webhook")
async def webhook(request: Request, stripe_signature: str = Header(default="")):
    secret = os.getenv('STRIPE_WEBHOOK_SECRET', '')
    if not secret.startswith('whsec_'):
        raise HTTPException(503, "Stripe webhook is not configured")
    try:
        event = plain(stripe.Webhook.construct_event(await request.body(), stripe_signature, secret))
    except Exception:
        raise HTTPException(400, "Invalid webhook signature") from None
    if event.get('livemode') is not False:
        raise HTTPException(400, "Live events are not accepted")
    # Re-read current provider state, so retries and out-of-order events are safe.
    import asyncio
    try:
        kind, obj = event['type'], event['data']['object']
        if kind in {'checkout.session.completed', 'checkout.session.async_payment_succeeded', 'checkout.session.expired'}:
            await asyncio.to_thread(reconcile_session, obj['id'])
        elif kind in {'invoice.paid', 'invoice.payment_failed', 'customer.subscription.updated', 'customer.subscription.deleted'}:
            sub_id = obj['id'] if kind.startswith('customer.') else (
                obj.get('subscription') or (obj.get('parent') or {}).get('subscription_details', {}).get('subscription'))
            db = store()
            with db.engine.connect() as conn:
                row = conn.execute(select(orders).join(links, links.c.order_id == orders.c.id)
                    .where(links.c.subscription == sub_id)).mappings().first()
            if row:
                await asyncio.to_thread(sync_subscription, provider(), sub_id, row)
    except HTTPException as error:
        if error.status_code != 404:
            raise
        raise HTTPException(503, "Checkout association is not ready; retry delivery") from None
    except Exception:
        raise HTTPException(503, "Webhook could not be reconciled; retry delivery") from None
    return {"received": True}
