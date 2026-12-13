"""Coach discovery, transparent quotes, provider routing and enquiry privacy."""

from datetime import datetime, timedelta, timezone

import coach_marketplace as market
import platform_store as ps
from sqlalchemy import select, update

from test_platform_foundation import WS, as_user, env  # noqa: F401


def listing(country="IN", provider="razorpay"):
    return {"bio": "I help beginners build repeatable technique and confidence.",
            "location_mode": "both", "city": "Chennai", "country": country,
            "languages": "English, Tamil", "duration_minutes": 60,
            "rate_minor": 120000, "payment_provider": provider, "published": True}


def tomorrow():
    return (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()


def test_public_directory_filters_and_hides_test_coaches(env, monkeypatch):
    monkeypatch.setattr(market, "store", lambda: env.db)
    as_user(env, "coach-one")
    saved = env.client.put(f"{WS}/marketplace/coach/listings/tennis", json=listing())
    assert saved.status_code == 200
    listing_id = saved.json()["id"]
    public = f"{WS}/marketplace/public/listings"
    main_list = env.client.get(public)
    assert main_list.status_code == 200
    assert [item["id"] for item in main_list.json()["listings"]] == [listing_id]
    assert main_list.json()["payment_collection_enabled"] is False
    assert env.client.get(public + "?discipline=chess").json()["listings"] == []
    assert env.client.get(public + "?country=US").json()["listings"] == []
    assert env.client.get(public + "?q=chennai").json()["listings"][0]["id"] == listing_id
    assert env.client.get(public + "?q=unmatched").json()["listings"] == []
    assert env.client.get(public + "?q=" + "x" * 81).status_code == 422
    with env.db.engine.begin() as conn:
        conn.execute(update(ps.users).where(ps.users.c.uid == "coach-one").values(is_test=1))
    assert env.client.get(public).json()["listings"] == []
    with env.db.engine.begin() as conn:
        conn.execute(update(ps.users).where(ps.users.c.uid == "coach-one").values(is_test=0))
        conn.execute(update(ps.coach_profiles).where(
            ps.coach_profiles.c.coach_uid == "coach-one").values(accepting=0))
    assert env.client.get(public).json()["listings"] == []


def test_india_listing_enquiry_and_no_fake_payout(env, monkeypatch):
    monkeypatch.setattr(market, "store", lambda: env.db)
    as_user(env, "coach-one")
    saved = env.client.put(f"{WS}/marketplace/coach/listings/tennis", json=listing())
    assert saved.status_code == 200, saved.text
    assert saved.json()["currency"] == "INR"
    listing_id = saved.json()["id"]
    assert saved.json()["payment_status"] == "not_collected"
    as_user(env, "alice")
    found = env.client.get(f"{WS}/marketplace/listings?discipline=tennis").json()
    assert len(found["listings"]) == 1
    assert found["listings"][0]["total_minor"] == 120000
    assert found["listings"][0]["platform_fee_minor"] == 0
    assert found["payment_collection_enabled"] is False
    body = {"listing_id": listing_id, "preferred_at": tomorrow(), "note": "Improve my serve"}
    assert env.client.post(f"{WS}/marketplace/client/enquiries", json=body).status_code == 403
    assert env.client.put(f"{WS}/age", json={"confirmed_18_or_over": True}).status_code == 200
    result = env.client.post(f"{WS}/marketplace/client/enquiries", json=body)
    assert result.status_code == 200, result.text
    enquiry_id = result.json()["id"]
    assert result.json()["payment_status"] == "not_collected"
    assert env.client.post(f"{WS}/marketplace/client/enquiries", json=body).status_code == 409
    as_user(env, "coach-two")
    assert env.client.put(f"{WS}/marketplace/coach/enquiries/{enquiry_id}/reply", json={
        "decision": "responded", "response": "Tuesday works"}).status_code == 404
    as_user(env, "coach-one")
    queue = env.client.get(f"{WS}/marketplace/coach/enquiries").json()
    assert queue["paid_minor"] == 0
    assert queue["enquiries"][0]["client_ref"].startswith("Client-")
    assert queue["enquiries"][0]["payout_status"] == "not_started"
    assert env.client.put(f"{WS}/marketplace/coach/enquiries/{enquiry_id}/reply", json={
        "decision": "responded", "response": "Tuesday works; let's agree on a time."}).status_code == 200
    as_user(env, "alice")
    own = env.client.get(f"{WS}/marketplace/client/enquiries").json()["enquiries"][0]
    assert own["coach_response"].startswith("Tuesday")
    assert own["status"] == "responded"
    assert own["payment_status"] == "not_collected"
    assert env.client.put(f"{WS}/marketplace/client/enquiries/{enquiry_id}/close").status_code == 200
    with env.db.engine.begin() as conn:
        assert ps.deletion_preview(conn, "alice")["removed"]["session_enquiries"] == 1
        ps.delete_account(conn, "alice")
        assert conn.execute(select(ps.session_enquiries.c.id)).all() == []


def test_provider_region_role_and_quote_snapshot(env, monkeypatch):
    monkeypatch.setattr(market, "store", lambda: env.db)
    as_user(env, "alice")
    assert env.client.put(f"{WS}/marketplace/coach/listings/chess", json=listing()).status_code == 403
    as_user(env, "coach-one")
    assert env.client.put(f"{WS}/marketplace/coach/listings/chess", json=listing("IN", "stripe")).status_code == 422
    assert env.client.put(f"{WS}/marketplace/coach/listings/chess", json=listing("US", "razorpay")).status_code == 422
    saved = env.client.put(f"{WS}/marketplace/coach/listings/chess", json=listing("US", "stripe"))
    assert saved.status_code == 200
    listing_id = saved.json()["id"]
    assert saved.json()["currency"] == "USD"
    as_user(env, "alice")
    env.client.put(f"{WS}/age", json={"confirmed_18_or_over": True})
    result = env.client.post(f"{WS}/marketplace/client/enquiries", json={
        "listing_id": listing_id, "preferred_at": tomorrow()})
    assert result.status_code == 200
    enquiry_id = result.json()["id"]
    as_user(env, "coach-one")
    changed = listing("US", "stripe")
    changed["rate_minor"] = 180000
    assert env.client.put(f"{WS}/marketplace/coach/listings/chess", json=changed).status_code == 200
    assert env.client.get(f"{WS}/marketplace/coach/enquiries").json()["enquiries"][0]["coach_rate_minor"] == 120000
    as_user(env, "bob")
    assert env.client.put(f"{WS}/marketplace/client/enquiries/{enquiry_id}/close").status_code == 404
