import asyncio
import base64
from concurrent.futures import ThreadPoolExecutor
import io
import json
import time
from plans import PLANS
import wave

from fastapi.testclient import TestClient
import httpx
import paytmchecksum
import pytest
from sqlalchemy import insert, select

import main
import premium_api as api
from premium_store import Store, accounts, orders, usage
from paytm_provider import PaytmStagingProvider
from sarvam_provider import SarvamProvider, validate_wav


@pytest.fixture
def db(tmp_path):
    return Store('sqlite:///' + str(tmp_path / 'premium.db'))


@pytest.fixture
def client(db, monkeypatch):
    monkeypatch.setattr(api, 'store', lambda:db)
    main.app.dependency_overrides[api.identity] = lambda:'alice'
    with TestClient(main.app) as client:
        yield client
    main.app.dependency_overrides.clear()


def activate(db, uid='alice'):
    with db.engine.begin() as conn:
        conn.execute(insert(accounts).values(uid=uid, expires=time.time()+3600, plan='plus'))


def make_order(db, uid='alice', key='test-key', order_id='HW_test'):
    row, _ = db.begin_order(uid,key,'999.00',order_id)
    db.attach(uid,row['id'],'SUB_test','token')
    return row['id']


def wav():
    target = io.BytesIO()
    with wave.open(target,'wb') as stream:
        stream.setnchannels(1); stream.setsampwidth(2); stream.setframerate(16000)
        stream.writeframes(b'\0\0' * 1600)
    return target.getvalue()


def test_config_no_secret_and_no_unapproved_checkout(monkeypatch):
    monkeypatch.setenv('SARVAM_API_KEY','do-not-expose')
    monkeypatch.setenv('PAYTM_MERCHANT_KEY','do-not-expose')
    monkeypatch.delenv('PREMIUM_LIMITS_APPROVED',raising=False)
    result = TestClient(main.app).get('/api/v1/config')
    assert result.status_code == 200
    assert 'do-not-expose' not in result.text
    assert result.json()['checkout'] is False
    assert result.json()['tracking'] == 'free'
    assert [p['amount_inr'] for p in result.json()['plans']] == ['0.00','999.00','3999.00','9999.00']
    assert result.json()['limits_status'] == 'draft'


def test_auth_not_configured_fails_closed(monkeypatch):
    monkeypatch.delenv('FIREBASE_PROJECT_ID',raising=False)
    assert TestClient(main.app).get('/api/v1/account').status_code == 503


def test_fake_bearer_rejected(monkeypatch):
    monkeypatch.setattr(api,'blockers',lambda:[])
    monkeypatch.setenv('FIREBASE_PROJECT_ID','project')
    from google.oauth2 import id_token
    def reject(*args,**kwargs): raise ValueError('secret error')
    monkeypatch.setattr(id_token,'verify_firebase_token',reject)
    result = TestClient(main.app).get('/api/v1/account',headers={'Authorization':'Bearer fake'})
    assert result.status_code == 401
    assert 'secret error' not in result.text


def test_free_user_cannot_invoke_ai(client,monkeypatch):
    monkeypatch.setenv('GEMINI_API_KEY','fake')
    monkeypatch.setenv('GEMINI_MODEL','test')
    result = client.post('/api/v1/coach',json={'question':'Plan','consent':True})
    assert result.status_code == 403


def test_one_remaining_unit_twenty_concurrent(db):
    activate(db)
    with ThreadPoolExecutor(max_workers=20) as pool:
        results = list(pool.map(lambda _:db.reserve('alice','ai',1),range(20)))
    assert sum(results) == 1
    with db.engine.connect() as conn:
        assert conn.execute(select(usage.c.count)).scalar_one() == 1


def test_many_confirmations_grant_once(db):
    order = make_order(db)
    with ThreadPoolExecutor(max_workers=12) as pool:
        results = list(pool.map(lambda _:db.grant('alice',order),range(20)))
    assert sum(results) == 1
    assert db.active('alice')
    assert not db.active('bob')
    assert db.order('bob',order) is None


def test_duplicate_checkout_and_customer_scoping(db):
    first, created = db.begin_order('alice','same-key','999.00','one')
    second, again = db.begin_order('alice','same-key','999.00','two')
    assert created and not again and second['id'] == first['id']
    other, created = db.begin_order('bob','same-key','999.00','three')
    assert created and other['id'] != first['id']
    next_try, created = db.begin_order('alice','different-key','999.00','four')
    assert not created and next_try['id'] == first['id']


def test_old_cancellation_cannot_revoke_new_access(db):
    first = make_order(db)
    db.grant('alice',first); db.cancel('alice',first)
    second = make_order(db,key='next-key',order_id='HW_second')
    db.grant('alice',second); db.cancel('alice',first)
    assert db.active('alice')


def test_cloud_sqlite_forbidden(monkeypatch,tmp_path):
    monkeypatch.setenv('K_SERVICE','run')
    with pytest.raises(ValueError): Store('sqlite:///' + str(tmp_path/'unsafe.db'))


def test_speech_requires_owned_verified_response(client,db,monkeypatch):
    activate(db)
    monkeypatch.setattr(api,'sarvam',lambda:object())
    db.save_reply('bob','a'*32,'Bob private reply')
    result = client.post('/api/v1/voice/speak',json={'response_id':'a'*32,'language':'hi-IN','consent':True})
    assert result.status_code == 404
    assert client.post('/api/v1/voice/speak',json={'text':'unverified','language':'hi-IN','consent':True}).status_code == 422


@pytest.mark.parametrize('audio',[b'',b'not WAV',b'x'*850001])
def test_audio_validation(audio):
    with pytest.raises(ValueError): validate_wav(audio)


def test_real_wav_format_and_sarvam_contract():
    validate_wav(wav())
    calls=[]
    def handler(request):
        calls.append(request)
        assert request.headers['api-subscription-key'] == 'fake'
        if request.url.path == '/speech-to-text':
            assert b'saaras:v4' in request.content
            return httpx.Response(200,json={'transcript':'I did not sleep well', 'language_code':'en-IN'})
        assert json.loads(request.content)['model'] == 'bulbul:v4-flash'
        return httpx.Response(200,json={'audios':[base64.b64encode(wav()).decode()]})
    provider = SarvamProvider('fake','shubh_enhi_ads',httpx.MockTransport(handler))
    assert asyncio.run(provider.transcribe(wav(),'en-IN'))['transcript'] == 'I did not sleep well'
    assert len(asyncio.run(provider.speak('A gentle day.','hi-IN'))) == 1
    assert len(calls) == 2


def test_missing_and_zero_are_distinct():
    assert api.observations(api.CoachInput(question='Plan',consent=True)) == []
    logs = api.observations(api.CoachInput(question='Plan',consent=True,sleep_hours=0))
    assert logs == [{'id':'sleep','value':0.0,'unit':'hours'}]


def test_paytm_neon_adapter_signing_and_staging_only():
    key='0123456789abcdef'
    def handler(request):
        assert request.url.host == 'securestage.paytmpayments.com'
        data = json.loads(request.content)
        compact = json.dumps(data['body'],separators=(',',':'),ensure_ascii=False)
        assert paytmchecksum.verifySignature(compact,key,data['head']['signature'])
        assert data['body']['requestType'] == 'NATIVE_SUBSCRIPTION'
        assert data['body']['subscriptionEnableRetry'] == '0'
        assert request.url.params['orderId'] == 'ORDER'
        return httpx.Response(200,json={'body':{'resultInfo':{'resultStatus':'S'},'txnToken':'token','subscriptionId':'SUB'}})
    provider = PaytmStagingProvider('MID',key,'https://example.com/api/v1/paytm/callback','C11',httpx.MockTransport(handler))
    assert asyncio.run(provider.create('ORDER','user@example','999.00'))['subscriptionId'] == 'SUB'
    assert not provider.verify_callback({'STATUS':'TXN_SUCCESS'})
    with pytest.raises(ValueError): asyncio.run(provider.create('ORDER','user','9e2'))
    with pytest.raises(ValueError): PaytmStagingProvider('MID',key,'http://example.com','C11')


def test_razorpay_adapter_accepts_test_only_and_checks_monthly_plan():
    import hashlib, hmac
    from razorpay_provider import RazorpayTestProvider
    key = "rzp_test_123456"
    def handler(request):
        assert request.url.host == "api.razorpay.com"
        assert request.headers["authorization"].startswith("Basic ")
        if request.url.path == "/v1/plans/plan_test_plus":
            return httpx.Response(200, json={"id":"plan_test_plus", "period":"monthly", "interval":1,
                "item":{"amount":99900,"currency":"INR"}})
        assert json.loads(request.content)["plan_id"] == "plan_test_plus"
        return httpx.Response(201, json={"id":"sub_test_123", "plan_id":"plan_test_plus"})
    provider = RazorpayTestProvider(key, "secret", "hook", {"plus":"plan_test_plus"},
                                    httpx.MockTransport(handler))
    result = asyncio.run(provider.create_subscription("plus", "opaque-reference", 99900))
    assert result["id"] == "sub_test_123"
    signature = hmac.new(b"secret", b"pay_test_1|sub_test_123", hashlib.sha256).hexdigest()
    assert provider.verify_checkout_signature("pay_test_1", "sub_test_123", signature)
    assert not provider.verify_checkout_signature("pay_test_1", "sub_other", signature)
    raw = b'{"event":"subscription.charged"}'
    whsig = hmac.new(b"hook", raw, hashlib.sha256).hexdigest()
    assert provider.verify_webhook_signature(raw, whsig)
    assert not provider.verify_webhook_signature(raw + b" ", whsig)
    with pytest.raises(ValueError): RazorpayTestProvider("rzp_live_wrong", "secret", "hook", {"plus":"p"})


def test_razorpay_webhook_rejects_signed_malformed_json_shape(client, monkeypatch):
    class Provider:
        def verify_webhook_signature(self, raw, signature):
            return signature == "verified"
    monkeypatch.setattr(api, "razorpay_test", lambda: Provider())
    result = client.post("/api/v1/razorpay/webhook", content=b"[]", headers={
        "x-razorpay-signature":"verified", "x-razorpay-event-id":"evt-malformed"})
    assert result.status_code == 400
    assert result.json()["detail"] == "Malformed webhook"


def test_personalized_plan_uses_only_consented_profile_and_returns_ephemeral_grounded_result(client, db, monkeypatch):
    import platform_store as ps
    import main as app_main
    profile = {"primary_goal":"strength", "food_pattern":"vegetarian", "raw_produce":True,
        "step_goal":9000, "strength_days":2, "favorite_activity":"walking",
        "meditation_minutes":5, "sleep_tracking":"manual", "allow_ai_personalization":True}
    with db.engine.begin() as conn:
        conn.execute(insert(ps.wellness_profiles).values(client_uid="alice",
            data=json.dumps(profile), updated_at=time.time()))
    activate(db)
    monkeypatch.setenv("PREMIUM_LIMITS_APPROVED", "true")
    monkeypatch.setenv("GEMINI_API_KEY", "fake")
    monkeypatch.setenv("GEMINI_MODEL", "test-model")
    requests = []
    reply = {"summary":"Here are a few flexible ideas.", "actions":[
        {"action":"Try a lentil-based meal with vegetables.", "reason":"This matches the food preference you shared.", "source_ids":["food_pattern"]}],
        "follow_up":"", "safety":"wellness"}
    class Interactions:
        async def create(self, **kwargs):
            requests.append(kwargs)
            return type("Result", (), {"output_text":json.dumps(reply)})()
    app_main.get_client = lambda: type("Client", (), {"aio":type("Aio", (), {"interactions":Interactions()})()})()
    async def check(*args): return {"grounded":{"probability":0.99,"confidence":0.99},
        "non_clinical":{"probability":0.99,"confidence":0.99}}
    monkeypatch.setattr(app_main, "verify_reply", check)
    result = client.post("/api/v1/personalized-plan", json={"consent":True})
    assert result.status_code == 200, result.text
    body = result.json()
    assert body["generated_by"] == "Gemini" and body["stored"] is False
    assert body["source_fields"] == ["primary_goal", "food_pattern", "raw_produce", "step_goal",
                                     "strength_days", "favorite_activity", "meditation_minutes",
                                     "sleep_tracking"]
    submitted = json.loads(requests[0]["input"])
    assert "alice" not in requests[0]["input"] and "allow_ai_personalization" not in requests[0]["input"]
    assert set(item["id"] for item in submitted["preferences"]) == set(body["source_fields"])


def test_personalized_plan_requires_ai_opt_in_and_paid_entitlement(client, db, monkeypatch):
    import platform_store as ps
    profile = {"primary_goal":"consistency", "food_pattern":"mixed", "raw_produce":True,
        "step_goal":10000, "strength_days":2, "favorite_activity":"walking",
        "meditation_minutes":5, "sleep_tracking":"manual", "allow_ai_personalization":False}
    with db.engine.begin() as conn:
        conn.execute(insert(ps.wellness_profiles).values(client_uid="alice",
            data=json.dumps(profile), updated_at=time.time()))
    monkeypatch.setenv("GEMINI_API_KEY", "fake")
    monkeypatch.setenv("GEMINI_MODEL", "test-model")
    assert client.post("/api/v1/personalized-plan", json={"consent":True}).status_code == 403
    profile["allow_ai_personalization"] = True
    with db.engine.begin() as conn:
        conn.execute(ps.wellness_profiles.update().where(ps.wellness_profiles.c.client_uid == "alice")
                     .values(data=json.dumps(profile)))
    assert client.post("/api/v1/personalized-plan", json={"consent":True}).status_code == 403


def test_ai_tool_tiers_are_explicit_and_free_tracking_stays_free(client, db, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "fake")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-4-neon")
    monkeypatch.setenv("PREMIUM_LIMITS_APPROVED", "true")
    body = {"tool_id":"plate_studio", "prompt":"Vegetarian dinner with lentils and spinach", "consent":True}
    assert client.post("/api/v1/ai/tool", json=body).status_code == 403
    activate(db)
    requests = []
    reply = {"summary":"Here are flexible dinner options.", "actions":[
        {"action":"Try lentils with spinach and rice.", "reason":"These ingredients were in your prompt.",
         "source_ids":["user_request"]}], "follow_up":"", "safety":"wellness"}
    class Interactions:
        async def create(self, **kwargs):
            requests.append(kwargs)
            return type("Result", (), {"output_text":json.dumps(reply)})()
    import main as app_main
    app_main.get_client = lambda: type("Client", (), {"aio":type("Aio", (), {"interactions":Interactions()})()})()
    async def check(*args):
        return {"grounded":{"probability":0.99,"confidence":0.99},
                "non_clinical":{"probability":0.99,"confidence":0.99}}
    monkeypatch.setattr(app_main, "verify_reply", check)
    result = client.post("/api/v1/ai/tool", json=body)
    assert result.status_code == 200, result.text
    assert result.json()["tool_title"] == "Plate Studio"
    assert result.json()["prompt_saved"] is False
    assert result.json()["reply_retention_hours"] == 24
    assert requests[0]["model"] == "gemini-4-neon"
    assert requests[0]["store"] is False
    sent = json.loads(requests[0]["input"])
    assert sent["facts"] == [{"id":"user_request", "value":body["prompt"]}]
    assert client.post("/api/v1/ai/tool", json={**body, "tool_id":"pattern_lab"}).status_code == 403


def test_ai_tool_rejects_bad_consent_and_unknown_sources(client, db, monkeypatch):
    activate(db)
    monkeypatch.setenv("PREMIUM_LIMITS_APPROVED", "true")
    monkeypatch.setenv("GEMINI_API_KEY", "fake")
    monkeypatch.setenv("GEMINI_MODEL", "test-model")
    base = {"tool_id":"calm_studio", "prompt":"A five-minute wind-down", "consent":True}
    assert client.post("/api/v1/ai/tool", json={**base, "consent":False}).status_code == 422
    import main as app_main
    bad_reply = {"summary":"Try this.", "actions":[
        {"action":"Do a breathing exercise.", "reason":"It may help.", "source_ids":["invented"]}],
        "follow_up":"", "safety":"wellness"}
    class Interactions:
        async def create(self, **kwargs):
            return type("Result", (), {"output_text":json.dumps(bad_reply)})()
    app_main.get_client = lambda: type("Client", (), {"aio":type("Aio", (), {"interactions":Interactions()})()})()
    assert client.post("/api/v1/ai/tool", json=base).status_code == 502


def test_catalog_describes_differentiated_ai_tools_without_promising_coaches():
    from plans import public_catalog
    catalog = {plan["id"]:plan for plan in public_catalog()}
    assert {tool["id"] for tool in catalog["plus"]["ai_tools"]} == {
        "plate_studio", "movement_mixer", "calm_studio", "daily_compass", "video_coach"}
    assert "Pattern Lab" in catalog["pro"]["comparison"]["what_you_get"]
    assert "not available to buy" in catalog["pro"]["comparison"]["status"]
    assert "not access to a human coach" in catalog["max"]["comparison"]["what_you_get"]
    assert catalog["pro"]["available"] is False and catalog["max"]["available"] is False


def test_razorpay_checkout_keeps_entitlement_pending_until_signed_charge(client, db, monkeypatch):
    monkeypatch.setenv("PREMIUM_LIMITS_APPROVED", "true")
    monkeypatch.setenv("RAZORPAY_TEST_ENABLED", "true")
    monkeypatch.setenv("RAZORPAY_KEY_ID", "rzp_test_abc123")
    monkeypatch.setenv("RAZORPAY_KEY_SECRET", "server-secret")
    monkeypatch.setenv("RAZORPAY_WEBHOOK_SECRET", "webhook-secret")
    monkeypatch.setenv("RAZORPAY_PLAN_PLUS", "plan_test_plus")
    class Provider:
        key_id = "rzp_test_abc123"
        async def create_subscription(self, plan, ref, amount):
            assert (plan, amount) == ("plus", 99900)
            return {"id":"sub_testcheckout"}
        def verify_checkout_signature(self, payment, sub, signature):
            return signature == "a" * 64 and payment == "pay_testcheckout" and sub == "sub_testcheckout"
        def verify_webhook_signature(self, raw, signature): return signature == "verified"
    monkeypatch.setattr(api, "razorpay_test", lambda:Provider())
    body = {"plan_id":"plus", "idempotency_key":"razorpay-test-idem-0001", "consent":True}
    created = client.post("/api/v1/razorpay/subscriptions", json=body)
    assert created.status_code == 200, created.text
    order = created.json()
    assert order["environment"] == "test" and order["amount"] == "999.00"
    verified = client.post(f"/api/v1/razorpay/subscriptions/{order['order_id']}/verify", json={
        "subscription_id":"sub_testcheckout", "payment_id":"pay_testcheckout", "signature":"a"*64})
    assert verified.status_code == 200 and verified.json()["entitlement_pending"]
    assert db.plan_id("alice") == "free"
    assert client.post(f"/api/v1/razorpay/subscriptions/{order['order_id']}/verify", json={
        "subscription_id":"sub_testcheckout", "payment_id":"pay_testcheckout", "signature":"b"*64}).status_code == 400
    assert db.plan_id("alice") == "free"


def test_razorpay_webhook_requires_signature_exact_amount_and_is_idempotent(client, db, monkeypatch):
    monkeypatch.setenv("PREMIUM_LIMITS_APPROVED", "true")
    monkeypatch.setenv("RAZORPAY_TEST_ENABLED", "true")
    monkeypatch.setenv("RAZORPAY_KEY_ID", "rzp_test_abc123")
    monkeypatch.setenv("RAZORPAY_KEY_SECRET", "server-secret")
    monkeypatch.setenv("RAZORPAY_WEBHOOK_SECRET", "webhook-secret")
    monkeypatch.setenv("RAZORPAY_PLAN_PLUS", "plan_test_plus")
    class Provider:
        def verify_webhook_signature(self, raw, signature): return signature == "verified"
    monkeypatch.setattr(api, "razorpay_test", lambda:Provider())
    order, _ = db.begin_order("alice", "razorpay-event-test-key", "999.00", "HW_RZP_test", plan="plus")
    db.attach("alice", order["id"], "sub_test_event", None)
    def send(event_id, payment_id, amount=99900, status="captured"):
        payload = {"event":"subscription.charged", "payload":{
            "subscription":{"entity":{"id":"sub_test_event", "plan_id":"plan_test_plus",
                                        "current_end":time.time()+29*86400}},
            "payment":{"entity":{"id":payment_id, "amount":amount, "currency":"INR", "status":status}}}}
        return client.post("/api/v1/razorpay/webhook", content=json.dumps(payload), headers={
            "x-razorpay-signature":"verified", "x-razorpay-event-id":event_id})
    assert send("evt_bad", "pay_bad", 100).json()["processed"] is False
    assert db.plan_id("alice") == "free"
    assert send("evt_good", "pay_good").json()["processed"] is True
    assert db.plan_id("alice") == "plus"
    expiry = db.plan_id("alice")
    assert send("evt_good", "pay_good").json()["duplicate"] is True
    assert send("evt_other", "pay_good").json()["duplicate"] is True
    assert client.post("/api/v1/razorpay/webhook", content=b"{}", headers={
        "x-razorpay-signature":"forged", "x-razorpay-event-id":"evt_forged"}).status_code == 400
    assert db.plan_id("alice") == expiry == "plus"


def test_razorpay_cancel_is_confirmed_and_keeps_current_period_access(client, db, monkeypatch):
    monkeypatch.setenv("PREMIUM_LIMITS_APPROVED", "true")
    monkeypatch.setenv("RAZORPAY_TEST_ENABLED", "true")
    monkeypatch.setenv("RAZORPAY_KEY_ID", "rzp_test_abc123")
    monkeypatch.setenv("RAZORPAY_KEY_SECRET", "server-secret")
    monkeypatch.setenv("RAZORPAY_WEBHOOK_SECRET", "webhook-secret")
    monkeypatch.setenv("RAZORPAY_PLAN_PLUS", "plan_test_plus")
    order, _ = db.begin_order("alice", "razorpay-cancel-test-key", "999.00", "HW_RZP_cancel", plan="plus")
    db.attach("alice", order["id"], "sub_testcancel", None)
    db.process_razorpay_event("evt_charge_cancel", "pay_charge_cancel", "sub_testcancel",
        "subscription.charged", 99900, "INR", "captured", time.time()+25*86400)
    class Provider:
        async def cancel(self, sub):
            assert sub == "sub_testcancel"
            return {"id":sub, "cancel_at_cycle_end":True}
    monkeypatch.setattr(api, "razorpay_test", lambda:Provider())
    result = client.post(f"/api/v1/razorpay/subscriptions/{order['id']}/cancel", json={})
    assert result.status_code == 200
    assert result.json()["state"] == "cancel_scheduled"
    assert result.json()["access_until_current_period_end"] is True
    assert db.active("alice")
    assert client.post(f"/api/v1/razorpay/subscriptions/{order['id']}/cancel", json={}).json()["state"] == "cancel_scheduled"


def test_razorpay_test_plan_is_checked_against_exact_amount(monkeypatch):
    from razorpay_provider import RazorpayTestProvider
    def handler(request):
        return httpx.Response(200, json={"id":"plan_test_plus", "period":"monthly", "interval":1,
            "item":{"amount":100,"currency":"INR"}})
    provider = RazorpayTestProvider("rzp_test_abc", "secret", "hook", {"plus":"plan_test_plus"},
                                    httpx.MockTransport(handler))
    with pytest.raises(ValueError): asyncio.run(provider.create_subscription("plus", "ref", 99900))


def test_mandate_is_not_payment(client,db,monkeypatch):
    order = make_order(db)
    monkeypatch.setenv('PAYTM_MID','MID')
    class Provider:
        async def status(self,*args):
            return {'mandate':{'subsId':'SUB_test','status':'ACTIVE'},
                    'payment':{'resultInfo':{'resultStatus':'PENDING'},'mid':'MID','orderId':order,'txnAmount':'999.00'}}
    provider=Provider()
    monkeypatch.setattr(api,'paytm',lambda:provider)
    assert client.post(f'/api/v1/subscriptions/{order}/verify',json={}).json()['premium'] is False


def test_verified_payment_amount_and_identity_match(client,db,monkeypatch):
    order = make_order(db)
    monkeypatch.setenv('PAYTM_MID','MID')
    class Provider:
        amount='899.00'
        async def status(self,*args):
            return {'mandate':{'subsId':'SUB_test','status':'ACTIVE'},
                    'payment':{'resultInfo':{'resultStatus':'TXN_SUCCESS'},'mid':'MID','orderId':order,'txnAmount':self.amount}}
    provider=Provider(); monkeypatch.setattr(api,'paytm',lambda:provider)
    assert client.post(f'/api/v1/subscriptions/{order}/verify',json={}).json()['premium'] is False
    provider.amount='999.00'
    assert client.post(f'/api/v1/subscriptions/{order}/verify',json={}).json()['premium'] is True
    assert client.post('/api/v1/subscriptions/another/verify',json={}).status_code == 404


def test_body_size_cap(client):
    assert client.post('/api/v1/coach',content='x'*9000).status_code == 413


def test_reply_deletion_and_expiry(db):
    db.save_reply('alice','a'*32,'Hello')
    assert db.reply('bob','a'*32) is None
    assert db.reply('alice','a'*32) == 'Hello'
    db.clear_replies('alice')
    assert db.reply('alice','a'*32) is None


def test_explicit_rejection_releases_pending_slot(db):
    db.begin_order('alice','first','999.00','first-order')
    db.reject('alice','first-order')
    row, created = db.begin_order('alice','second','999.00','second-order')
    assert created and row['id'] == 'second-order'


def test_unpaid_mandate_can_be_cancelled_with_real_adapter(client,db,monkeypatch):
    order = make_order(db)
    def handler(request):
        if request.url.path == '/subscription/checkStatus':
            body={'resultInfo':{'status':'SUCCESS'},'status':'REJECT','subStatus':'MERCHANT_CANCELLED','subsId':'SUB_test'}
        elif request.url.path == '/v3/order/status':
            body={'resultInfo':{'resultStatus':'TXN_FAILURE'}}
        else:
            body={'resultInfo':{'status':'SUCCESS'}}
        return httpx.Response(200,json={'body':body})
    provider=PaytmStagingProvider('MID','0123456789abcdef','https://example.com/callback','C11',httpx.MockTransport(handler))
    monkeypatch.setattr(api,'paytm',lambda:provider)
    assert client.post(f'/api/v1/subscriptions/{order}/cancel',json={}).json()['state'] == 'cancelled'
    assert not db.active('alice')


def test_unsigned_or_forged_callback_cannot_unlock(client,db,monkeypatch):
    order=make_order(db)
    class Provider:
        def verify_callback(self,params): return False
    monkeypatch.setattr(api,'paytm',lambda:Provider())
    result=client.post('/api/v1/paytm/callback',data={'ORDERID':order,'STATUS':'TXN_SUCCESS'})
    assert result.status_code == 200 and not db.active('alice')
    result=client.post('/api/v1/paytm/callback',data={'ORDERID':order,'CHECKSUMHASH':'forged'})
    assert result.status_code == 400 and not db.active('alice')


def test_twenty_requests_one_allowance_one_provider_invocation(db,monkeypatch):
    from types import SimpleNamespace
    activate(db)
    monkeypatch.setattr(api,'store',lambda:db)
    monkeypatch.setattr(api,'_provider_slots',asyncio.Semaphore(2))
    for key,value in {'GEMINI_API_KEY':'mock-only','GEMINI_MODEL':'mock-model','PREMIUM_LIMITS_APPROVED':'true'}.items():
        monkeypatch.setenv(key,value)
    # Leave exactly one Plus unit, without overriding the server-owned tier limit.
    with db.engine.begin() as conn:
        conn.execute(insert(usage).values(key=f"alice:ai:{time.strftime('%Y-%m',time.gmtime())}",count=99))
    calls=[]
    async def create(**kwargs):
        calls.append(kwargs)
        await asyncio.sleep(.01)
        return SimpleNamespace(output_text=json.dumps({'summary':'You logged 7 hours of sleep.',
          'actions':[{'action':'Consider a quiet pause.','reason':'You logged stress 3/5.','source_ids':['stress']}],
          'follow_up':'','safety':'wellness'}))
    async def verify(*args): return {'grounded':{'probability':.99,'confidence':.99}}
    monkeypatch.setattr(main,'get_client',lambda:SimpleNamespace(aio=SimpleNamespace(interactions=SimpleNamespace(create=create))))
    monkeypatch.setattr(main,'verify_reply',verify)
    main.app.dependency_overrides[api.identity]=lambda:'alice'
    async def exercise():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),base_url='http://test') as client:
            return await asyncio.gather(*[client.post('/api/v1/coach',json={
                'question':'Plan','sleep_hours':7,'stress':3,'consent':True}) for _ in range(20)])
    try:
        responses=asyncio.run(exercise())
        assert sum(r.status_code == 200 for r in responses) == 1
        assert len(calls) == 1
        assert all(r.status_code in {200,429,503} for r in responses)
        result=next(r.json() for r in responses if r.status_code == 200)
        assert db.reply('alice',result['response_id'])
        assert db.reply('bob',result['response_id']) is None
    finally:
        main.app.dependency_overrides.clear()


@pytest.mark.parametrize('plan_id,price,ai_limit,voice_limit',[('plus','999.00',100,30)])
def test_verified_order_grants_exact_plan_and_limits(client,db,monkeypatch,plan_id,price,ai_limit,voice_limit):
    row,_=db.begin_order('alice','chosen-tier',price,'tier-order',plan=plan_id)
    db.attach('alice',row['id'],'SUB_test','token')
    assert db.plan_id('alice') == 'free'
    db.grant('alice',row['id'])
    result=client.get('/api/v1/account').json()
    assert result['plan_id'] == plan_id
    assert result['limits'] == {'ai':ai_limit,'voice':voice_limit}
    assert result['used'] == {'ai':0,'voice':0}
    monkeypatch.setenv('PREMIUM_LIMITS_APPROVED','true')
    month=time.strftime('%Y-%m',time.gmtime())
    with db.engine.begin() as conn:
        conn.execute(insert(usage).values(key=f'alice:ai:{month}',count=ai_limit))
    with pytest.raises(Exception) as exc:
        api.consume('alice','ai')
    assert exc.value.status_code == 429
    db.cancel('alice',row['id'])
    assert client.get('/api/v1/account').json()['plan_id'] == 'free'


def test_prices_and_idempotency_cannot_be_changed_by_client(db):
    with pytest.raises(ValueError):
        db.begin_order('alice','cheap','1.00','cheap-order',plan='plus')
    db.begin_order('alice','same-idem','999.00','first-order',plan='plus')
    with pytest.raises(ValueError):
        db.begin_order('alice','same-idem','9999.00','second-order',plan='max')


def test_checkout_requires_paid_plan_id_and_forbids_custom_amount(client):
    data={'idempotency_key':'test-idempotency-key','consent':True}
    assert client.post('/api/v1/subscriptions',json=data).status_code == 422
    assert client.post('/api/v1/subscriptions',json={**data,'plan_id':'free'}).status_code == 422
    assert client.post('/api/v1/subscriptions',json={**data,'plan_id':'max','amount':'1.00'}).status_code == 422


def test_legacy_active_flag_does_not_unlock_a_tier(client,db,monkeypatch):
    with db.engine.begin() as conn:
        conn.execute(insert(accounts).values(uid='alice',expires=time.time()+3600,plan='free'))
    assert client.get('/api/v1/account').json()['premium'] is False
    with pytest.raises(Exception) as exc:
        api.consume('alice','ai')
    assert exc.value.status_code == 403


def test_usage_limits_need_approval(db,monkeypatch):
    activate(db)
    monkeypatch.setattr(api,'store',lambda:db)
    monkeypatch.delenv('PREMIUM_LIMITS_APPROVED',raising=False)
    with pytest.raises(Exception) as exc:
        api.consume('alice','voice')
    assert exc.value.status_code == 503


@pytest.mark.parametrize('plan_id', ['pro', 'max'])
def test_P01_planned_tiers_cannot_be_checked_out(client, db, monkeypatch, plan_id):
    called = []
    monkeypatch.setattr(api, 'paytm', lambda: called.append(1))
    body = {'plan_id': plan_id, 'idempotency_key': 'planned-tier-key-0001', 'consent': True}
    assert client.post('/api/v1/subscriptions', json=body).status_code == 409
    assert not called
    with pytest.raises(ValueError):
        db.begin_order('alice', 'planned', PLANS[plan_id]['amount_inr'], 'planned-order', plan=plan_id)


@pytest.mark.parametrize('plan_id,amount',[('plus','999.00')])
def test_checkout_uses_server_price_and_payment_assigns_plan(client,db,monkeypatch,plan_id,amount):
    calls=[]
    monkeypatch.setenv('PAYTM_MID','MID')
    class Provider:
        async def create(self,order_id,customer_id,price):
            calls.append((order_id,price))
            return {'subscriptionId':'SUB_test','txnToken':'token'}
        async def status(self,order_id,subscription):
            return {'mandate':{'subsId':'SUB_test','status':'ACTIVE'},
                'payment':{'resultInfo':{'resultStatus':'TXN_SUCCESS'},
                           'orderId':order_id,'mid':'MID','txnAmount':amount}}
    monkeypatch.setattr(api,'paytm',lambda:Provider())
    body={'plan_id':plan_id,'idempotency_key':'same-idempotency-key','consent':True}
    first=client.post('/api/v1/subscriptions',json=body)
    assert first.status_code == 200
    result=first.json()
    assert result['amount'] == amount and result['plan_id'] == plan_id
    assert db.plan_id('alice') == 'free'
    assert client.post('/api/v1/subscriptions',json=body).json()['order_id'] == result['order_id']
    assert len(calls) == 1 and calls[0][1] == amount
    assert client.post(f"/api/v1/subscriptions/{result['order_id']}/verify",json={}).json()['premium'] is True
    assert client.get('/api/v1/account').json()['plan_id'] == plan_id


def test_additive_migration_never_upgrades_legacy_account(tmp_path):
    from sqlalchemy import create_engine, text
    url='sqlite:///' + str(tmp_path/'legacy.db')
    engine=create_engine(url)
    with engine.begin() as conn:
        conn.exec_driver_sql('CREATE TABLE premium_accounts (uid VARCHAR(128) PRIMARY KEY, expires FLOAT NOT NULL, origin VARCHAR(64))')
        conn.execute(text('INSERT INTO premium_accounts (uid,expires) VALUES (:uid,:expires)'),
                     {'uid':'legacy','expires':time.time()+86400})
    migrated=Store(url)
    assert migrated.plan_id('legacy') == 'free'
    assert not migrated.active('legacy')
