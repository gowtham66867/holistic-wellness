import hashlib
import hmac
import json
import time
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

import main
import stripe_billing as billing
from platform_auth import Actor, current_actor
from premium_store import Store, accounts


class Record(dict):
    def __getattr__(self, name):
        return self[name]


@pytest.fixture
def setup(tmp_path, monkeypatch):
    db = Store('sqlite:///' + str(tmp_path / 'stripe.db'))
    monkeypatch.setattr(billing, 'store', lambda: db)
    monkeypatch.setattr(billing, 'blockers', lambda: [])
    monkeypatch.setenv('PREMIUM_LIMITS_APPROVED', 'true')
    monkeypatch.setenv('STRIPE_TEST_ENABLED', 'true')
    monkeypatch.setenv('STRIPE_SECRET_KEY', 'rk_test_not_a_real_key')
    monkeypatch.setenv('STRIPE_WEBHOOK_SECRET', 'whsec_test_signing_secret')
    monkeypatch.setenv('STRIPE_RETURN_ORIGIN', 'http://127.0.0.1:8787')
    main.app.dependency_overrides[current_actor] = lambda: Actor('alice', 'client')
    session = Record(id='cs_test_demo', livemode=False, url='https://checkout.stripe.com/c/pay/cs_test_demo',
                     status='open', payment_status='unpaid', amount_total=99900, currency='inr',
                     mode='subscription', subscription='sub_demo')
    sub = Record(id='sub_demo', customer='cus_alice', livemode=False, status='active', metadata={},
        items={'data': [{'quantity': 1, 'current_period_end': int(time.time()) + 30 * 86400,
            'price': {'currency': 'inr', 'unit_amount': 99900,
                      'recurring': {'interval': 'month', 'interval_count': 1}}}]},
        latest_invoice={'status': 'paid', 'amount_paid': 99900, 'currency': 'inr'})
    calls = []

    def create(params, options):
        calls.append((params, options))
        session['client_reference_id'] = params['client_reference_id']
        sub['metadata'] = params['subscription_data']['metadata']
        return session

    fake = SimpleNamespace(v1=SimpleNamespace(
        checkout=SimpleNamespace(sessions=SimpleNamespace(create=create, retrieve=lambda sid: session)),
        billing_portal=SimpleNamespace(sessions=SimpleNamespace(create=lambda params: Record(
            url='https://billing.stripe.com/p/session/test_demo'))),
        subscriptions=SimpleNamespace(retrieve=lambda sid, params=None: sub,
            update=lambda sid, params: Record(livemode=False, cancel_at_period_end=True))))
    monkeypatch.setattr(billing.stripe, 'StripeClient', lambda *a, **k: fake)
    with TestClient(main.app) as client:
        yield client, db, session, sub, calls
    main.app.dependency_overrides.clear()


def begin(client, **kwargs):
    return client.post('/api/v1/stripe/checkout', json={
        'plan_id': 'plus', 'idempotency_key': 'checkout-test-key-1234', 'consent': True, **kwargs})


def test_catalog_reports_stripe_test_checkout_consistently(setup):
    client = setup[0]
    config = client.get('/api/v1/config').json()
    assert config['stripe_checkout'] is True
    assert config['checkout_provider'] == 'stripe_test'
    assert config['checkout'] is True
    plus = next(plan for plan in config['plans'] if plan['id'] == 'plus')
    assert plus['comparison']['status'] == 'Stripe test checkout available'
    assert 'test only' in plus['price_label'].lower()


def test_create_and_retry_keep_one_order(setup):
    client, db, session, sub, calls = setup
    first = begin(client)
    assert first.status_code == 200
    assert begin(client).json() == first.json()
    assert len(calls) == 1
    assert calls[0][0]['line_items'][0]['price_data']['unit_amount'] == 99900
    assert not db.active('alice')


def test_redirect_cannot_grant_and_verified_payment_is_idempotent(setup):
    client, db, session, sub, calls = setup
    begin(client)
    path = '/api/v1/stripe/sessions/cs_test_demo/reconcile'
    assert not client.post(path).json()['active']
    assert not db.active('alice')
    session.update(status='complete', payment_status='paid')
    assert client.post(path).json()['active']
    with db.engine.connect() as conn:
        expiry = conn.execute(select(accounts.c.expires)).scalar_one()
    assert client.post(path).json()['active']
    with db.engine.connect() as conn:
        assert conn.execute(select(accounts.c.expires)).scalar_one() == expiry
    assert begin(client).status_code == 409
    assert client.post('/api/v1/stripe/cancel').json()['cancel_at_period_end']
    assert db.active('alice')


@pytest.mark.parametrize('tamper', ['amount', 'owner', 'live', 'invoice'])
def test_mismatched_payment_never_grants(setup, tamper):
    client, db, session, sub, calls = setup
    begin(client)
    session.update(status='complete', payment_status='paid')
    if tamper == 'amount': session['amount_total'] = 1
    if tamper == 'owner': session['client_reference_id'] = 'someone_else'
    if tamper == 'live': sub['livemode'] = True
    if tamper == 'invoice': sub['latest_invoice']['status'] = 'open'
    response = client.post('/api/v1/stripe/sessions/cs_test_demo/reconcile')
    assert response.status_code in (200, 502)
    assert not db.active('alice')


def test_cross_account_and_unavailable_tiers(setup):
    client, db, *_ = setup
    begin(client)
    main.app.dependency_overrides[current_actor] = lambda: Actor('bob', 'client')
    assert client.post('/api/v1/stripe/sessions/cs_test_demo/reconcile').status_code == 404
    assert client.post('/api/v1/stripe/cancel').status_code == 404
    assert begin(client, plan_id='max').status_code == 409
    assert begin(client, amount=1).status_code == 422
    assert begin(client, consent=False).status_code == 422


def signed_event(client, kind, obj, live=False):
    body = json.dumps({'id': 'evt_demo', 'type': kind, 'livemode': live,
                       'data': {'object': obj}}).encode()
    stamp = str(int(time.time()))
    signature = hmac.new(b'whsec_test_signing_secret', stamp.encode() + b'.' + body, hashlib.sha256).hexdigest()
    return client.post('/api/v1/stripe/webhook', content=body,
        headers={'Stripe-Signature': f't={stamp},v1={signature}'})


def test_webhook_signature_replay_renewal_and_cancellation(setup):
    client, db, session, sub, _ = setup
    begin(client)
    assert client.post('/api/v1/stripe/webhook', content=b'{}').status_code == 400
    assert signed_event(client, 'checkout.session.completed', {'id': session.id}, live=True).status_code == 400
    session.update(status='complete', payment_status='paid')
    for _ in range(2):
        assert signed_event(client, 'checkout.session.completed', {'id': session.id}).status_code == 200
    assert db.active('alice')
    sub['items']['data'][0]['current_period_end'] += 30 * 86400
    assert signed_event(client, 'invoice.paid', {'subscription': 'sub_demo'}).status_code == 200
    sub['status'] = 'canceled'
    assert signed_event(client, 'customer.subscription.deleted', {'id': 'sub_demo'}).status_code == 200
    assert not db.active('alice')


def test_live_keys_and_bad_origins_disabled(setup, monkeypatch):
    client, *_ = setup
    monkeypatch.setenv('STRIPE_SECRET_KEY', 'sk_live_should_never_work')
    assert not client.get('/api/v1/stripe/status').json()['ready']
    assert begin(client).status_code == 503
    monkeypatch.setenv('STRIPE_SECRET_KEY', 'sk_test_key')
    monkeypatch.setenv('STRIPE_RETURN_ORIGIN', 'https://example.com/redirect')
    assert begin(client).status_code == 503
    assert 'sk_test_key' not in client.get('/api/v1/stripe/status').text


def test_missing_webhook_keeps_checkout_disabled(setup, monkeypatch):
    client, db, *_ = setup
    monkeypatch.delenv('STRIPE_WEBHOOK_SECRET')
    assert not client.get('/api/v1/stripe/status').json()['ready']
    assert begin(client).status_code == 503
    assert not db.active('alice')


def activate(setup):
    client, db, session, sub, _ = setup
    begin(client)
    session.update(status='complete', payment_status='paid')
    assert client.post('/api/v1/stripe/sessions/cs_test_demo/reconcile').json()['active']
    return client, db, sub


def test_billing_summary_and_portal_are_owner_scoped(setup, monkeypatch):
    client, db, sub = activate(setup)
    summary = client.get('/api/v1/stripe/billing')
    assert summary.status_code == 200
    assert summary.json()['active']
    assert not summary.json()['portal_available']
    assert 'cus_alice' not in summary.text
    assert client.post('/api/v1/stripe/portal').status_code == 503
    monkeypatch.setenv('STRIPE_PORTAL_CONFIGURATION', 'bpc_test')
    assert client.post('/api/v1/stripe/portal').json()['url'].startswith('https://billing.stripe.com/')
    main.app.dependency_overrides[current_actor] = lambda: Actor('bob', 'client')
    assert client.get('/api/v1/stripe/billing').status_code == 404
    assert client.post('/api/v1/stripe/portal').status_code == 404


@pytest.mark.parametrize('status', ['unpaid', 'paused', 'incomplete', 'incomplete_expired', 'trialing'])
def test_nonpaying_states_revoke_without_new_access(setup, status):
    client, db, sub = activate(setup)
    sub['status'] = status
    assert signed_event(client, 'customer.subscription.updated', {'id': 'sub_demo'}).status_code == 200
    assert not db.active('alice')


def test_failed_renewal_does_not_extend_verified_period(setup):
    client, db, sub = activate(setup)
    with db.engine.connect() as conn:
        original = conn.execute(select(accounts.c.expires)).scalar_one()
    sub['status'] = 'past_due'
    sub['latest_invoice']['status'] = 'open'
    sub['items']['data'][0]['current_period_end'] += 30 * 86400
    assert signed_event(client, 'invoice.payment_failed', {'subscription': 'sub_demo'}).status_code == 200
    with db.engine.connect() as conn:
        assert conn.execute(select(accounts.c.expires)).scalar_one() == original


@pytest.mark.parametrize('tamper', ['customer', 'metadata', 'live'])
def test_portal_rejects_provider_ownership_mismatch(setup, monkeypatch, tamper):
    client, db, sub = activate(setup)
    monkeypatch.setenv('STRIPE_PORTAL_CONFIGURATION', 'bpc_test')
    if tamper == 'customer': sub['customer'] = None
    if tamper == 'metadata': sub['metadata'] = {}
    if tamper == 'live': sub['livemode'] = True
    assert client.post('/api/v1/stripe/portal').status_code == 502


@pytest.mark.parametrize('key', ['sk_live_no', 'rk_live_no', '', 'not_a_key'])
def test_every_non_test_key_fails_closed(setup, monkeypatch, key):
    client, *_ = setup
    monkeypatch.setenv('STRIPE_SECRET_KEY', key)
    assert not client.get('/api/v1/stripe/status').json()['ready']
    assert begin(client).status_code == 503


def test_staff_cannot_buy_or_manage_client_billing(setup):
    client, *_ = setup
    main.app.dependency_overrides[current_actor] = lambda: Actor('coach', 'coach')
    for method, path in [('post', '/api/v1/stripe/checkout'), ('get', '/api/v1/stripe/billing'),
                         ('post', '/api/v1/stripe/portal'), ('post', '/api/v1/stripe/cancel')]:
        response = begin(client) if path.endswith('/checkout') else getattr(client, method)(path)
        assert response.status_code == 403
