"""Who is calling, what they may do, and an audit event for every decision.

Roles and status come only from the `users` table, looked up on every request.
Nothing sent by the browser (body, header, query) can change a role.
"""

import os
import time
from dataclasses import dataclass

from fastapi import Depends, Header, HTTPException, Request
from sqlalchemy import insert, select

import platform_config as cfg
import platform_store as ps
from premium_api import store, verify_token_claims

GENERIC_DENIED = "This item isn't available to your account."


@dataclass(frozen=True)
class Actor:
    uid: str
    role: str


LOCAL_HOSTS = {"127.0.0.1", "::1", "localhost"}


def local_test_sign_in_enabled(request):
    """Test sign-in for seeded test accounts, on this computer only.

    Requires PLATFORM_LOCAL_TEST_SIGN_IN=true, is refused whenever Cloud Run's
    K_SERVICE is set, and only accepts requests addressed to and coming from localhost.
    """
    if os.getenv("PLATFORM_LOCAL_TEST_SIGN_IN") != "true" or os.getenv("K_SERVICE"):
        return False
    client_host = request.client.host if request.client else ""
    return request.url.hostname in LOCAL_HOSTS and client_host in LOCAL_HOSTS | {"testclient"}


def verified_claims(request: Request, authorization: str = Header(default="")):
    """Verified Firebase claims plus the raw token (needed for revocation checks)."""
    if authorization.startswith("Bearer test:") and local_test_sign_in_enabled(request):
        uid = authorization[12:]
        db = store()
        with db.engine.connect() as conn:
            row = conn.execute(select(ps.users.c.is_test).where(ps.users.c.uid == uid)).first()
        # Only accounts created by the local seed script (is_test=1) can be used this way.
        if row is None or not row.is_test:
            raise HTTPException(401, "Test sign-in works only for seeded test accounts.")
        return {"sub": uid, "iat": time.time(), "email_verified": True, "_token": "",
                "_local_test": True, "firebase": {"sign_in_second_factor": "local-test"}}
    claims = verify_token_claims(authorization)
    return {**claims, "_token": authorization[7:]}


def platform_ready():
    missing = cfg.platform_blockers()
    if missing:
        raise HTTPException(503, "The coach workspace is not configured on this server.")


def firebase_revocation_check(token):
    """Ask Firebase whether this staff token was revoked or the user disabled (D12).

    Fails closed: if the Admin SDK isn't installed or initialised, staff routes are
    reported as not configured rather than silently skipping the check.
    """
    mode = cfg.settings()["D12_staff_revocation_check"]
    if mode == "local_dev_only":
        if os.getenv("K_SERVICE"):
            raise HTTPException(503, "Staff sign-in checks are not configured.")
        return
    if mode != "firebase_admin":
        raise HTTPException(503, "Staff sign-in checks are not configured.")
    try:
        import firebase_admin
        from firebase_admin import auth as firebase_auth
    except ImportError:
        raise HTTPException(503, "Staff sign-in checks are not configured.") from None
    try:
        app = firebase_admin.get_app()
    except ValueError:
        app = firebase_admin.initialize_app()
    try:
        firebase_auth.verify_id_token(token, app=app, check_revoked=True)
    except Exception:
        raise HTTPException(401, "Please sign in again.") from None


# Replaced in tests; production uses the Firebase Admin SDK.
revocation_check = firebase_revocation_check


def _deny(db, uid, role, action, client_uid=None, status=403, message=GENERIC_DENIED, code=None):
    with db.engine.begin() as conn:
        ps.write_audit(conn, uid, role, action, client_uid, outcome="denied",
                       detail={"code": code} if code else None)
    raise HTTPException(status, message)


def current_actor(claims=Depends(verified_claims)):
    platform_ready()
    db = store()
    uid = claims["sub"]
    now = time.time()
    with db.engine.begin() as conn:
        row = conn.execute(select(ps.users).where(ps.users.c.uid == uid)).mappings().first()
        if row is None:
            # A first-time signed-in person is a client. Staff roles exist only by provisioning.
            conn.execute(insert(ps.users).values(uid=uid, role="client", status="active",
                                                 created_at=now, is_test=0))
            row = {"role": "client", "status": "active", "tokens_valid_after": 0}
    role = row["role"]
    if row["status"] != "active":
        _deny(db, uid, role, "sign_in", code="deactivated")
    if float(claims.get("iat", 0)) < float(row["tokens_valid_after"] or 0):
        _deny(db, uid, role, "sign_in", status=401, message="Please sign in again.", code="token_revoked")
    if role in cfg.STAFF_ROLES:
        second_factor = (claims.get("firebase") or {}).get("sign_in_second_factor")
        if cfg.settings()["D12_staff_mfa_required"] and not second_factor:
            _deny(db, uid, role, "sign_in", message="Staff accounts must sign in with two-step verification.",
                  code="mfa_required")
        try:
            if not claims.get("_local_test"):
                revocation_check(claims["_token"])
        except HTTPException as error:
            code = "revoked" if error.status_code == 401 else "revocation_unavailable"
            with db.engine.begin() as conn:
                ps.write_audit(conn, uid, role, "sign_in", outcome="denied", detail={"code": code})
            raise
    return Actor(uid=uid, role=role)


# ── Authorization matrix (prompt section 6) ────────────────────────────────

SELF_ACTIONS = {"checkin.write", "checkin.read_own", "checkin.delete", "consent.write",
                "consent.read", "account.delete", "account.preview", "access_log.read",
                "profile.write", "wellness_profile.read", "wellness_profile.write",
                "wellness_profile.delete", "chess.client", "marketplace.client",
                "engagement.client"}
COACH_CLIENT_ACTIONS = {"checkin.read", "draft.generate", "draft.review"}
ROLE_FOR = {
    **{action: "client" for action in SELF_ACTIONS},
    **{action: "coach" for action in COACH_CLIENT_ACTIONS},
    "clients.list": "coach",
    "chess.coach": "coach",
    "marketplace.coach": "coach",
    "engagement.coach": "coach",
    "coach.provision": "admin", "assignment.manage": "admin", "cohort.manage": "admin",
    "audit.read": "admin", "overview.read": "admin",
}


def coach_access(conn, coach_uid, client_uid, action):
    """Pure check, no audit. Returns the fields this coach may see, or None if denied."""
    client = conn.execute(select(ps.users.c.role, ps.users.c.status).where(
        ps.users.c.uid == client_uid)).first()
    if client is None or client.role != "client" or client.status != "active":
        return None
    assignment = ps.open_assignment(conn, client_uid)
    if assignment is None or assignment["coach_uid"] != coach_uid:
        return None
    consent = ps.current_consent(conn, client_uid)
    fields = ps.shared_fields(consent)
    if not fields:
        return None
    if action == "draft.generate" and "ai_draft" not in consent["scopes"]:
        return None
    return {"fields": fields, "consent": consent}


def authorize(actor, action, client_uid=None, detail=None):
    """Decide, write exactly one audit event, and raise a generic 403 if denied."""
    db = store()
    needed = ROLE_FOR.get(action)
    if needed is None:
        raise RuntimeError(f"Unknown action {action}")
    if actor.role != needed:
        _deny(db, actor.uid, actor.role, action, client_uid, code="role")
    access = None
    if action in COACH_CLIENT_ACTIONS:
        with db.engine.connect() as conn:
            access = coach_access(conn, actor.uid, client_uid, action)
        if access is None:
            _deny(db, actor.uid, actor.role, action, client_uid, code="no_access")
    subject = actor.uid if action in SELF_ACTIONS else client_uid
    with db.engine.begin() as conn:
        event_id = ps.write_audit(conn, actor.uid, actor.role, action, subject, detail=detail)
    return {"event_id": event_id, **(access or {})}


def resolve_client_ref(conn, coach_uid, ref):
    """Map a masked client reference to a UID, only among this coach's open assignments."""
    rows = conn.execute(select(ps.assignments.c.client_uid).where(
        ps.assignments.c.coach_uid == coach_uid, ps.assignments.c.ended_at.is_(None))).all()
    for row in rows:
        if ps.masked_ref(row.client_uid) == ref:
            return row.client_uid
    return None
