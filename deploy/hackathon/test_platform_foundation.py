"""Milestone 1 acceptance: access and identity (A01-A20), deletion and retention."""

import json
import time
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, insert, select, update

import coach_access as workspace
import main
import platform_auth
import platform_store as ps
import premium_api
import premium_store
from premium_store import Store

SECRET = "r" * 40
SALT = "s" * 40
WS = "/api/v1/workspace"


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("PLATFORM_REF_SECRET", SECRET)
    monkeypatch.setenv("PLATFORM_AUDIT_SALT", SALT)
    monkeypatch.setenv("WELLNESS_ADMIN_UIDS", "owner")
    monkeypatch.setenv("WELLNESS_COACH_UIDS", "coach-one,coach-two")
    monkeypatch.setenv("COACH_AI_ENABLED", "false")
    db = Store("sqlite:///" + str(tmp_path / "platform.db"))
    import coach_drafts
    import workspace_features
    for module in (workspace, platform_auth, workspace_features, coach_drafts):
        monkeypatch.setattr(module, "store", lambda: db)
    monkeypatch.setattr(platform_auth, "revocation_check", lambda token: None)
    state = {"uid": "alice", "mfa": True, "iat": time.time()}

    def claims():
        extra = {"firebase": {"sign_in_second_factor": "totp"}} if state["mfa"] else {}
        return {"sub": state["uid"], "iat": state["iat"], "email_verified": True,
                "_token": "test-token", **extra}

    main.app.dependency_overrides[platform_auth.verified_claims] = claims
    with TestClient(main.app) as client:
        yield SimpleNamespace(client=client, state=state, db=db)
    main.app.dependency_overrides.clear()


def as_user(e, uid, mfa=True):
    e.state.update(uid=uid, mfa=mfa, iat=time.time())


def share(e, uid, scopes=("coach_view:sleep", "coach_view:movement", "coach_view:stress")):
    as_user(e, uid)
    assert e.client.put(f"{WS}/age", json={"confirmed_18_or_over": True}).status_code == 200
    r = e.client.put(f"{WS}/consent", json={"scopes": list(scopes), "notice_version": 1})
    assert r.status_code == 200, r.text


def checkin(e, uid, **values):
    as_user(e, uid)
    r = e.client.put(f"{WS}/checkin", json=values or {"sleep_hours": 7.25, "movement_minutes": 30, "stress": 2})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def assign(e, client_uid, coach_uid="coach-one"):
    as_user(e, "owner")
    r = e.client.put(f"{WS}/assignments", json={"client_uid": client_uid, "coach_uid": coach_uid})
    assert r.status_code == 200, r.text


def ref(uid):
    return ps.masked_ref(uid)


def audit_rows(e):
    with e.db.engine.connect() as conn:
        return [dict(r) for r in conn.execute(select(ps.audit_events)).mappings()]


def setup_shared(e, uid="alice", coach="coach-one"):
    checkin(e, uid)
    share(e, uid)
    assign(e, uid, coach)


# ── A01-A03: identity verification (real verification path, faked Google call) ──

@pytest.fixture
def real_identity(env, monkeypatch):
    main.app.dependency_overrides.clear()
    for key, value in (("FIREBASE_PROJECT_ID", "proj"), ("FIREBASE_WEB_API_KEY", "web"),
                       ("DATABASE_URL", "sqlite:///unused.db")):
        monkeypatch.setenv(key, value)
    return env


def test_A01_unauthenticated_is_rejected(real_identity):
    assert real_identity.client.get(f"{WS}/me").status_code == 401


def test_A02_expired_token_is_rejected(real_identity, monkeypatch):
    import google.oauth2.id_token as id_token

    def expired(*_args, **_kwargs):
        raise ValueError("Token expired")
    monkeypatch.setattr(id_token, "verify_firebase_token", expired)
    r = real_identity.client.get(f"{WS}/me", headers={"Authorization": "Bearer abc"})
    assert r.status_code == 401


def test_A03_unverified_email_is_rejected(real_identity, monkeypatch):
    import google.oauth2.id_token as id_token
    monkeypatch.setattr(id_token, "verify_firebase_token", lambda *a, **k: {
        "sub": "alice", "iss": "https://securetoken.google.com/proj", "email_verified": False})
    r = real_identity.client.get(f"{WS}/me", headers={"Authorization": "Bearer abc"})
    assert r.status_code == 401


# ── A04-A10: roles and resource access ──────────────────────────────────────

def test_A04_role_spoofing_is_ignored(env):
    as_user(env, "alice")
    assert env.client.get(f"{WS}/me", headers={"X-Role": "admin"}).json()["role"] == "client"
    r = env.client.put(f"{WS}/assignments", headers={"X-Role": "admin"},
                       json={"client_uid": "alice", "coach_uid": "coach-one"})
    assert r.status_code == 403
    assert env.client.put(f"{WS}/consent", json={"share_checkin": True, "role": "admin"}).status_code == 422
    assert env.client.get(f"{WS}/audit?role=admin").status_code == 403


def test_A05_client_cannot_reach_coach_routes(env):
    setup_shared(env, "alice")
    as_user(env, "bob")
    assert env.client.get(f"{WS}/clients").status_code == 403
    assert env.client.get(f"{WS}/clients/{ref('alice')}/checkin").status_code == 403
    assert env.client.post(f"{WS}/clients/{ref('alice')}/draft").status_code == 403


def test_A06_client_cannot_reach_admin_routes(env):
    checkin(env, "alice")
    as_user(env, "alice")
    assert env.client.put(f"{WS}/assignments", json={"client_uid": "alice", "coach_uid": "coach-one"}).status_code == 403
    assert env.client.delete(f"{WS}/assignments/alice").status_code == 403
    assert env.client.get(f"{WS}/audit").status_code == 403


def test_A07_coach_cannot_reach_admin_routes(env):
    checkin(env, "alice")
    as_user(env, "coach-one")
    assert env.client.put(f"{WS}/assignments", json={"client_uid": "alice", "coach_uid": "coach-one"}).status_code == 403
    assert env.client.get(f"{WS}/audit").status_code == 403
    assert env.client.put(f"{WS}/checkin", json={"stress": 3}).status_code == 403


def test_A08_admin_cannot_read_checkins_by_any_route(env):
    setup_shared(env, "alice")
    as_user(env, "owner")
    for path in (f"{WS}/clients", f"{WS}/clients/{ref('alice')}/checkin", f"{WS}/checkins",
                 f"{WS}/clients/alice/checkin"):
        assert env.client.get(path).status_code == 403, path
    assert env.client.post(f"{WS}/clients/{ref('alice')}/draft").status_code == 403
    def contains_health_value(value):
        if isinstance(value, dict):
            return any(contains_health_value(item) for item in value.values())
        if isinstance(value, list):
            return any(contains_health_value(item) for item in value)
        return value == 7.25 or value == '7.25'

    assert not contains_health_value(env.client.get(f"{WS}/audit").json())


def test_A09_coach_cannot_read_unassigned_client(env):
    checkin(env, "alice")
    share(env, "alice")
    as_user(env, "coach-one")
    assert env.client.get(f"{WS}/clients/{ref('alice')}/checkin").status_code == 403


def test_A10_guessing_is_indistinguishable_from_no_access(env):
    setup_shared(env, "alice", "coach-two")
    as_user(env, "coach-one")
    real = env.client.get(f"{WS}/clients/{ref('alice')}/checkin")
    fake = env.client.get(f"{WS}/clients/Client-DEADBEEF/checkin")
    raw = env.client.get(f"{WS}/clients/alice/checkin")
    assert real.status_code == fake.status_code == raw.status_code == 403
    assert real.json() == fake.json() == raw.json()


# ── A11-A14: account state, staff security, reassignment ────────────────────

def test_A11_deactivated_account_is_denied_everywhere(env):
    setup_shared(env, "alice")
    with env.db.engine.begin() as conn:
        conn.execute(update(ps.users).where(ps.users.c.uid == "coach-one").values(status="deactivated"))
        conn.execute(update(ps.users).where(ps.users.c.uid == "alice").values(status="deactivated"))
    as_user(env, "coach-one")
    assert env.client.get(f"{WS}/me").status_code == 403
    assert env.client.get(f"{WS}/clients").status_code == 403
    as_user(env, "alice")
    assert env.client.get(f"{WS}/consent").status_code == 403


def test_A12_staff_without_second_factor_is_denied(env):
    as_user(env, "coach-one", mfa=False)
    r = env.client.get(f"{WS}/clients")
    assert r.status_code == 403 and "two-step" in r.json()["detail"]
    as_user(env, "owner", mfa=False)
    assert env.client.get(f"{WS}/audit").status_code == 403
    as_user(env, "alice", mfa=False)
    assert env.client.get(f"{WS}/me").status_code == 200


def test_A13_revoked_tokens_are_denied(env, monkeypatch):
    as_user(env, "coach-one")
    with env.db.engine.begin() as conn:
        conn.execute(update(ps.users).where(ps.users.c.uid == "coach-one")
                     .values(tokens_valid_after=time.time() + 10))
    assert env.client.get(f"{WS}/clients").status_code == 401

    def revoked(_token):
        raise HTTPException(401, "Please sign in again.")
    monkeypatch.setattr(platform_auth, "revocation_check", revoked)
    as_user(env, "coach-two")
    assert env.client.get(f"{WS}/clients").status_code == 401
    # Without the Firebase Admin SDK, staff checks fail closed as "not configured".
    monkeypatch.setattr(platform_auth, "revocation_check", platform_auth.firebase_revocation_check)
    monkeypatch.setenv("STAFF_REVOCATION_CHECK", "firebase_admin")
    assert env.client.get(f"{WS}/clients").status_code == 503


def test_A14_reassignment_removes_old_coach_access_immediately(env):
    setup_shared(env, "alice", "coach-one")
    as_user(env, "coach-one")
    assert env.client.get(f"{WS}/clients/{ref('alice')}/checkin").status_code == 200
    assign(env, "alice", "coach-two")
    as_user(env, "coach-one")
    assert env.client.get(f"{WS}/clients/{ref('alice')}/checkin").status_code == 403
    assert env.client.get(f"{WS}/clients").json() == {"clients": []}
    as_user(env, "coach-two")
    assert env.client.get(f"{WS}/clients/{ref('alice')}/checkin").status_code == 200
    with env.db.engine.connect() as conn:
        rows = conn.execute(select(ps.assignments).where(ps.assignments.c.client_uid == "alice")).mappings().all()
    assert len(rows) == 2 and sum(r["ended_at"] is None for r in rows) == 1


# ── A15-A16: input validation ───────────────────────────────────────────────

def test_A15_malformed_payloads_are_rejected(env):
    as_user(env, "alice")
    bad = [
        ("put", "/checkin", {"sleep_hours": "seven"}),
        ("put", "/checkin", {"sleep_hours": 30}),
        ("put", "/checkin", {"stress": 9}),
        ("put", "/checkin", {}),
        ("put", "/checkin", {"stress": 2, "extra": 1}),
        ("put", "/consent", {"scopes": ["coach_view:everything"], "notice_version": 1}),
        ("put", "/consent", {"scopes": ["coach_view:sleep"], "notice_version": 0}),
        ("put", "/consent", {"scopes": ["ai_draft"], "notice_version": 1}),
        ("put", "/consent", {"share_checkin": True, "scopes": [], "notice_version": 1}),
        ("put", "/age", {"confirmed_18_or_over": False}),
        ("post", "/account/delete", {"confirm": "yes"}),
    ]
    for method, path, body in bad:
        r = getattr(env.client, method)(WS + path, json=body)
        assert r.status_code == 422, (path, body, r.status_code)
    long_note = {"stress": 2, "context_text": "x" * 281}
    assert env.client.put(f"{WS}/checkin", json=long_note).status_code == 422


def test_A16_oversized_body_is_rejected(env):
    as_user(env, "alice")
    r = env.client.put(f"{WS}/checkin", content=b'{"context_text":"' + b"x" * 9000 + b'"}',
                       headers={"Content-Type": "application/json"})
    assert r.status_code == 413


# ── A17-A20: audit and migration ────────────────────────────────────────────

def test_A17_each_decision_writes_exactly_one_audit_event(env):
    setup_shared(env, "alice")
    as_user(env, "coach-one")
    before = len(audit_rows(env))
    assert env.client.get(f"{WS}/clients/{ref('alice')}/checkin").status_code == 200
    rows = audit_rows(env)
    assert len(rows) == before + 1 and rows[-1]["outcome"] == "allowed"
    assert rows[-1]["action"] == "checkin.read" and rows[-1]["subject_client_ref"] == "alice"
    as_user(env, "coach-two")
    before = len(audit_rows(env))
    assert env.client.get(f"{WS}/clients/{ref('alice')}/checkin").status_code == 403
    rows = audit_rows(env)
    assert len(rows) == before + 1 and rows[-1]["outcome"] == "denied"


def test_A18_audit_events_contain_no_health_values(env):
    checkin(env, "alice", sleep_hours=6.75, stress=4, context_text="PRIVATEWORD")
    share(env, "alice", ("coach_view:sleep", "coach_view:context_text"))
    assign(env, "alice")
    as_user(env, "coach-one")
    env.client.get(f"{WS}/clients/{ref('alice')}/checkin")
    dump = json.dumps(audit_rows(env))
    assert "6.75" not in dump and "PRIVATEWORD" not in dump
    with env.db.engine.begin() as conn, pytest.raises(ValueError):
        ps.write_audit(conn, "x", "client", "test", detail={"sleep_hours": 7})


def test_A19_admin_reading_audit_is_itself_audited(env):
    as_user(env, "owner")
    before = len(audit_rows(env))
    r = env.client.get(f"{WS}/audit?outcome=denied")
    assert r.status_code == 200
    rows = audit_rows(env)
    assert len(rows) == before + 1 and rows[-1]["action"] == "audit.read"
    # Raw account IDs are never shown in the audit view.
    assert "alice" not in json.dumps(r.json()) and "coach-one" not in json.dumps(r.json())


def test_A20_migration_converts_old_consent_to_revoked(tmp_path, monkeypatch):
    monkeypatch.setenv("WELLNESS_ADMIN_UIDS", "owner")
    monkeypatch.setenv("WELLNESS_COACH_UIDS", "coach-one")
    engine = create_engine("sqlite:///" + str(tmp_path / "legacy.db"))
    premium_store.metadata.create_all(engine)
    now = time.time()
    with engine.begin() as conn:
        conn.execute(insert(premium_store.coach_consents).values(client_uid="alice", shared=1, updated_at=now))
        conn.execute(insert(premium_store.coach_checkins).values(
            client_uid="alice", sleep_hours=7, movement_minutes=20, stress=3, updated_at=now))
        conn.execute(insert(premium_store.coach_assignments).values(
            client_uid="alice", coach_uid="coach-one", assigned_at=now))
        conn.execute(insert(premium_store.coach_audit).values(
            id="a1", actor_uid="alice", client_uid="alice", action="consent_on", created_at=now))
    ps.init_platform(engine)
    ps.init_platform(engine)  # idempotent
    with engine.connect() as conn:
        assert ps.current_consent(conn, "alice") is None
        old = conn.execute(select(ps.consents)).mappings().all()
        assert len(old) == 1 and old[0]["version"] == 0 and old[0]["revoked_at"] is not None
        rows = conn.execute(select(ps.checkins)).mappings().all()
        assert len(rows) == 1 and rows[0]["legacy"] == 1 and rows[0]["stress_1_5"] == 3
        assert ps.open_assignment(conn, "alice")["coach_uid"] == "coach-one"
        roles = dict(conn.execute(select(ps.users.c.uid, ps.users.c.role)).all())
        assert roles == {"alice": "client", "owner": "admin", "coach-one": "coach"}
        # Legacy tables are kept, not dropped.
        assert conn.execute(select(premium_store.coach_checkins)).first() is not None


# ── Consent behaviour (D6, D7, D13) ─────────────────────────────────────────

def test_age_confirmation_is_required_before_sharing(env):
    as_user(env, "alice")
    r = env.client.put(f"{WS}/consent", json={"scopes": ["coach_view:sleep"], "notice_version": 1})
    assert r.status_code == 403 and "18" in r.json()["detail"]
    assert env.client.put(f"{WS}/checkin", json={"stress": 3}).status_code == 200


def test_narrowed_consent_hides_fields_including_history(env):
    checkin(env, "alice", sleep_hours=7, stress=4)
    share(env, "alice", ("coach_view:sleep", "coach_view:stress"))
    assign(env, "alice")
    as_user(env, "coach-one")
    view = env.client.get(f"{WS}/clients/{ref('alice')}/checkin").json()["checkin"]
    assert view["sleep_hours"] == 7 and view["stress"] == 4
    share(env, "alice", ("coach_view:sleep",))
    as_user(env, "coach-one")
    view = env.client.get(f"{WS}/clients/{ref('alice')}/checkin").json()["checkin"]
    assert "stress" not in view and "stress" in view["not_shared"]
    as_user(env, "alice")
    assert env.client.put(f"{WS}/consent", json={"share_checkin": False}).status_code == 200
    as_user(env, "coach-one")
    assert env.client.get(f"{WS}/clients/{ref('alice')}/checkin").status_code == 403


def test_blank_fields_are_not_provided_not_zero(env):
    checkin(env, "alice", stress=2)
    share(env, "alice", ("coach_view:sleep", "coach_view:stress"))
    assign(env, "alice")
    as_user(env, "coach-one")
    view = env.client.get(f"{WS}/clients/{ref('alice')}/checkin").json()["checkin"]
    assert view["sleep_hours"] is None and "sleep" in view["not_provided"]
    assert view["source"] == "self_reported" and view["submitted_at"] > 0


def test_admin_is_not_assignable_and_capacity_is_enforced(env, monkeypatch):
    checkin(env, "alice")
    as_user(env, "owner")
    assert env.client.put(f"{WS}/assignments", json={"client_uid": "owner", "coach_uid": "coach-one"}).status_code == 422
    assert env.client.put(f"{WS}/assignments", json={"client_uid": "alice", "coach_uid": "owner"}).status_code == 422
    assert env.client.put(f"{WS}/assignments", json={"client_uid": "nobody", "coach_uid": "coach-one"}).status_code == 422
    with env.db.engine.begin() as conn:
        conn.execute(update(ps.coach_profiles).where(ps.coach_profiles.c.coach_uid == "coach-one").values(capacity=1))
    assign(env, "alice")
    checkin(env, "bob")
    as_user(env, "owner")
    r = env.client.put(f"{WS}/assignments", json={"client_uid": "bob", "coach_uid": "coach-one"})
    assert r.status_code == 409


# ── Deletion ────────────────────────────────────────────────────────────────

def _insert_draft(e, client_uid, checkin_ids, state="pending_review", coach="coach-one", **times):
    now = time.time()
    draft_id = ps.new_id()
    with e.db.engine.begin() as conn:
        conn.execute(insert(ps.drafts).values(
            id=draft_id, client_uid=client_uid, coach_uid=coach, created_at=times.get("created", now),
            expires_at=times.get("expires", now + 14 * 86400), consent_version=1,
            input_checkin_ids=json.dumps(checkin_ids), state=state,
            state_changed_at=times.get("changed", now), content='{"summary":"x"}'))
    return draft_id


def _draft(e, draft_id):
    with e.db.engine.connect() as conn:
        return conn.execute(select(ps.drafts).where(ps.drafts.c.id == draft_id)).mappings().first()


def test_deleting_a_checkin_hides_it_and_withdraws_drafts(env):
    first = checkin(env, "alice", sleep_hours=6)
    second = checkin(env, "alice", sleep_hours=8)
    share(env, "alice")
    assign(env, "alice")
    draft = _insert_draft(env, "alice", [second])
    other = _insert_draft(env, "alice", [first])
    as_user(env, "alice")
    assert env.client.delete(f"{WS}/checkins/{second}").json()["drafts_withdrawn"] == 1
    assert _draft(env, draft)["state"] == "withdrawn" and _draft(env, draft)["content"] == "{}"
    assert _draft(env, other)["state"] == "pending_review"
    as_user(env, "coach-one")
    assert env.client.get(f"{WS}/clients/{ref('alice')}/checkin").json()["checkin"]["sleep_hours"] == 6
    as_user(env, "alice")
    assert env.client.delete(f"{WS}/checkins/{second}").status_code == 404
    assert [c["id"] for c in env.client.get(f"{WS}/checkins").json()["checkins"]] == [first]


def test_account_deletion_cascades_and_pseudonymises_audit(env):
    setup_shared(env, "alice")
    cid = checkin(env, "alice")
    _insert_draft(env, "alice", [cid])
    with env.db.engine.begin() as conn:
        conn.execute(insert(ps.coach_notes).values(id="n1", coach_uid="coach-one", client_uid="alice",
                                                   text="note", created_at=time.time()))
    as_user(env, "alice")
    preview = env.client.get(f"{WS}/account/deletion-preview").json()
    assert preview["removed"]["checkins"] == 2 and "access log" in preview["kept"]["access_log"]
    r = env.client.post(f"{WS}/account/delete", json={"confirm": "DELETE MY COACHING DATA"})
    assert r.status_code == 200
    with env.db.engine.connect() as conn:
        for table in (ps.checkins, ps.drafts, ps.consents, ps.assignments, ps.coach_notes):
            assert conn.execute(select(table).where(table.c.client_uid == "alice")).first() is None
        assert conn.execute(select(ps.users).where(ps.users.c.uid == "alice")).first() is None
        assert conn.execute(select(premium_store.coach_checkins).where(
            premium_store.coach_checkins.c.client_uid == "alice")).first() is None
    dump = json.dumps(audit_rows(env))
    assert '"alice"' not in dump and "deleted:" in dump


# ── Retention jobs (D3, D5, check-in purge) ─────────────────────────────────

def test_retention_jobs_apply_configured_periods(env):
    cid = checkin(env, "alice")
    share(env, "alice")
    assign(env, "alice")
    day, now = 86400, time.time()
    pending = _insert_draft(env, "alice", [cid], expires=now - 1)
    rejected = _insert_draft(env, "alice", [cid], state="rejected", changed=now - 8 * day)
    recent_reject = _insert_draft(env, "alice", [cid], state="rejected", changed=now - 1 * day)
    approved = _insert_draft(env, "alice", [cid], state="approved")
    with env.db.engine.begin() as conn:
        conn.execute(update(ps.checkins).where(ps.checkins.c.id == cid).values(deleted_at=now - 31 * day))
        ps.write_audit(conn, "system", "system", "old_event", now=now - 400 * day)
    counts = ps.run_retention(env.db.engine)
    assert _draft(env, pending)["state"] == "expired"
    assert _draft(env, rejected) is None and _draft(env, recent_reject) is not None
    assert _draft(env, approved) is not None  # assignment still open
    assert counts["checkins_purged"] == 1 and counts["audit_purged"] == 1
    with env.db.engine.begin() as conn:
        conn.execute(update(ps.assignments).where(ps.assignments.c.client_uid == "alice")
                     .values(ended_at=now - 31 * day, ended_reason="unassigned"))
    ps.run_retention(env.db.engine)
    assert _draft(env, approved) is None


# ── Ported AI draft checks (full draft workflow is milestone 5) ─────────────

def _fake_model(monkeypatch, output, on_call=None):
    class FakeInteractions:
        async def create(self, **kwargs):
            assert kwargs["store"] is False
            payload = json.loads(kwargs["input"])
            assert all(set(item) == {"id", "value", "unit"} for item in payload["logs"])
            if on_call:
                on_call()
            return SimpleNamespace(output_text=json.dumps(output))
    monkeypatch.setattr(main, "get_client", lambda: SimpleNamespace(
        aio=SimpleNamespace(interactions=FakeInteractions())))

    async def verified(*_):
        return {"grounded": {"probability": 0.99}, "non_clinical": {"probability": 0.99}}
    monkeypatch.setattr(main, "verify_reply", verified)
    monkeypatch.setenv("COACH_AI_ENABLED", "true")
    monkeypatch.setenv("GEMINI_MODEL", "test-model")
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")


OUTPUT = {"summary": "Shared observations are available for review.",
          "actions": [{"action": "Ask about a short walk.", "reason": "Movement was logged.",
                       "source_ids": ["movement"]}], "follow_up": "", "safety": "wellness"}


def test_draft_requires_ai_consent_and_checks_sources(env, monkeypatch):
    setup_shared(env, "alice")
    _fake_model(monkeypatch, OUTPUT)
    as_user(env, "coach-one")
    assert env.client.post(f"{WS}/clients/{ref('alice')}/draft").status_code == 403
    share(env, "alice", ("coach_view:sleep", "coach_view:movement", "coach_view:stress", "ai_draft"))
    as_user(env, "coach-one")
    r = env.client.post(f"{WS}/clients/{ref('alice')}/draft")
    assert r.status_code == 200 and r.json()["requires_human_review"] is True
    bad = {**OUTPUT, "actions": [{**OUTPUT["actions"][0], "source_ids": ["invented"]}]}
    _fake_model(monkeypatch, bad)
    assert env.client.post(f"{WS}/clients/{ref('alice')}/draft").status_code == 502


def test_draft_is_discarded_when_consent_is_revoked_mid_generation(env, monkeypatch):
    setup_shared(env, "alice")
    share(env, "alice", ("coach_view:sleep", "coach_view:movement", "coach_view:stress", "ai_draft"))
    assign(env, "alice")

    def revoke():
        with env.db.engine.begin() as conn:
            conn.execute(update(ps.consents).where(ps.consents.c.client_uid == "alice")
                         .values(revoked_at=time.time()))
    _fake_model(monkeypatch, OUTPUT, on_call=revoke)
    as_user(env, "coach-one")
    r = env.client.post(f"{WS}/clients/{ref('alice')}/draft")
    assert r.status_code == 409
    actions = [row["action"] for row in audit_rows(env)]
    assert "draft_discarded_access_changed" in actions and "draft_generated" not in actions
    # The post-generation check is not counted as a second read of the client's data.
    assert actions.count("checkin.read") == 0
