"""Coach platform schema, one-time legacy migration, deletion and retention.

All tables are additive. Legacy coach_* tables are never dropped or altered; their
rows are copied once (see migrate_legacy) and removed only through client deletion.
"""

import hashlib
import hmac
import json
import os
import time
from uuid import uuid4

from sqlalchemy import (Column, Float, Index, Integer, MetaData, String, Table, Text,
                        delete, insert, inspect, select, update)

import platform_config as cfg

metadata = MetaData()

users = Table("users", metadata,
    Column("uid", String(128), primary_key=True),
    Column("role", String(16), nullable=False),            # client | coach | admin
    Column("status", String(16), nullable=False),          # active | deactivated
    Column("display_name", String(80)),
    Column("is_test", Integer, nullable=False, default=0),
    Column("age_confirmed", Integer, nullable=False, default=0),
    Column("tokens_valid_after", Float, nullable=False, default=0),
    Column("created_at", Float, nullable=False))

coach_profiles = Table("coach_profiles", metadata,
    Column("coach_uid", String(128), primary_key=True),
    Column("public_name", String(80), nullable=False),
    Column("qualification_summary", String(280), nullable=False, default=""),
    Column("capacity", Integer, nullable=False),
    Column("accepting", Integer, nullable=False, default=1),
    Column("service_status", String(16), nullable=False, default="not_staffed"))

assignments = Table("assignments", metadata,
    Column("id", String(32), primary_key=True),
    Column("client_uid", String(128), nullable=False),
    Column("coach_uid", String(128), nullable=False),
    Column("assigned_at", Float, nullable=False),
    Column("ended_at", Float),
    Column("ended_reason", String(32)),
    Column("assigned_by", String(128), nullable=False))
# At most one open assignment per client, enforced by the database.
Index("uq_open_assignment", assignments.c.client_uid, unique=True,
      sqlite_where=assignments.c.ended_at.is_(None),
      postgresql_where=assignments.c.ended_at.is_(None))

consents = Table("consents", metadata,
    Column("id", String(32), primary_key=True),
    Column("client_uid", String(128), nullable=False, index=True),
    Column("version", Integer, nullable=False),
    Column("scopes", Text, nullable=False),
    Column("notice_text_hash", String(64), nullable=False),
    Column("granted_at", Float, nullable=False),
    Column("revoked_at", Float))

checkins = Table("checkins", metadata,
    Column("id", String(32), primary_key=True),
    Column("client_uid", String(128), nullable=False, index=True),
    Column("submitted_at", Float, nullable=False),
    Column("local_date", String(10), nullable=False),
    Column("tz_offset_minutes", Integer, nullable=False),
    Column("sleep_hours", Float),
    Column("movement_minutes", Integer),
    Column("stress_1_5", Integer),
    Column("energy_1_5", Integer),
    Column("available_minutes", Integer),
    Column("context_text", String(1000)),
    Column("source", String(16), nullable=False, default="self_reported"),
    Column("supersedes_id", String(32)),
    Column("legacy", Integer, nullable=False, default=0),
    Column("deleted_at", Float))

drafts = Table("drafts", metadata,
    Column("id", String(32), primary_key=True),
    Column("client_uid", String(128), nullable=False, index=True),
    Column("coach_uid", String(128), nullable=False),
    Column("created_at", Float, nullable=False),
    Column("expires_at", Float, nullable=False),
    Column("consent_version", Integer, nullable=False),
    Column("input_checkin_ids", Text, nullable=False),
    Column("state", String(16), nullable=False),
    Column("state_changed_at", Float, nullable=False),
    Column("content", Text, nullable=False),
    Column("coach_edit", Text),
    Column("verification", Text),
    Column("reviewed_at", Float))

coach_notes = Table("coach_notes", metadata,
    Column("id", String(32), primary_key=True),
    Column("coach_uid", String(128), nullable=False),
    Column("client_uid", String(128), nullable=False, index=True),
    Column("text", String(2000), nullable=False),
    Column("created_at", Float, nullable=False))

cohorts = Table("cohorts", metadata,
    Column("id", String(32), primary_key=True),
    Column("name", String(80), nullable=False),
    Column("is_test", Integer, nullable=False, default=0),
    Column("created_at", Float, nullable=False))

cohort_members = Table("cohort_members", metadata,
    Column("id", String(32), primary_key=True),
    Column("cohort_id", String(32), nullable=False),
    Column("client_uid", String(128), nullable=False, index=True),
    Column("joined_at", Float, nullable=False),
    Column("left_at", Float))

audit_events = Table("audit_events", metadata,
    Column("id", String(32), primary_key=True),
    Column("at", Float, nullable=False, index=True),
    Column("actor_uid", String(128), nullable=False),
    Column("actor_role", String(16), nullable=False),
    Column("action", String(48), nullable=False),
    Column("subject_client_ref", String(128)),
    Column("detail", Text, nullable=False, default="{}"),
    Column("outcome", String(8), nullable=False))   # allowed | denied

coach_reviews = Table("coach_reviews", metadata,
    Column("id", String(32), primary_key=True),
    Column("coach_uid", String(128), nullable=False),
    Column("client_uid", String(128), nullable=False, index=True),
    Column("at", Float, nullable=False))

platform_settings = Table("platform_settings", metadata,
    Column("key", String(48), primary_key=True),
    Column("value", String(200), nullable=False),
    Column("updated_at", Float, nullable=False),
    Column("updated_by", String(128), nullable=False))

safety_flags = Table("safety_flags", metadata,
    Column("id", String(32), primary_key=True),
    Column("client_uid", String(128), nullable=False, index=True),
    Column("checkin_id", String(32), nullable=False),
    Column("kind", String(24), nullable=False),
    Column("at", Float, nullable=False),
    Column("resolved_at", Float))

platform_migrations = Table("platform_migrations", metadata,
    Column("name", String(64), primary_key=True),
    Column("applied_at", Float, nullable=False))

# Client-owned onboarding preferences. Never exposed to coaches by default.
wellness_profiles = Table("client_wellness_profiles", metadata,
    Column("client_uid", String(128), primary_key=True),
    Column("data", Text, nullable=False),
    Column("updated_at", Float, nullable=False))

# Chess is a separate coaching pack. Imported games are private until explicitly shared.
chess_games = Table("chess_games", metadata,
    Column("id", String(32), primary_key=True),
    Column("client_uid", String(128), nullable=False, index=True),
    Column("title", String(120), nullable=False),
    Column("pgn", Text, nullable=False),
    Column("moves", Text, nullable=False),
    Column("previous_game_id", String(32)),
    Column("shared", Integer, nullable=False, default=0),
    Column("progress_note", String(1000)),
    Column("created_at", Float, nullable=False))

chess_moments = Table("chess_moments", metadata,
    Column("id", String(32), primary_key=True),
    Column("game_id", String(32), nullable=False, index=True),
    Column("ply", Integer, nullable=False),
    Column("question", String(500), nullable=False),
    Column("reasoning", String(1200)),
    Column("feedback", String(1200)),
    Column("practice_question", String(500)),
    Column("practice_answer", String(1200)),
    Column("practice_feedback", String(1200)),
    Column("created_at", Float, nullable=False))

# Coach-discovery pilot. Amounts are quotes, not collected payments or payouts.
coach_listings = Table("coach_listings", metadata,
    Column("id", String(32), primary_key=True),
    Column("coach_uid", String(128), nullable=False, index=True),
    Column("discipline", String(24), nullable=False),
    Column("bio", String(1000), nullable=False),
    Column("location_mode", String(16), nullable=False),
    Column("city", String(80)),
    Column("country", String(80)),
    Column("languages", String(120), nullable=False),
    Column("duration_minutes", Integer, nullable=False),
    Column("rate_minor", Integer, nullable=False),
    Column("currency", String(3), nullable=False),
    Column("payment_provider", String(16), nullable=False),
    Column("published", Integer, nullable=False, default=0),
    Column("updated_at", Float, nullable=False))
Index("uq_coach_listing_discipline", coach_listings.c.coach_uid,
      coach_listings.c.discipline, unique=True)

session_enquiries = Table("session_enquiries", metadata,
    Column("id", String(32), primary_key=True),
    Column("listing_id", String(32), nullable=False),
    Column("client_uid", String(128), nullable=False, index=True),
    Column("coach_uid", String(128), nullable=False, index=True),
    Column("discipline", String(24), nullable=False),
    Column("preferred_at", Float, nullable=False),
    Column("note", String(600)),
    Column("rate_minor", Integer, nullable=False),
    Column("platform_fee_minor", Integer, nullable=False, default=0),
    Column("currency", String(3), nullable=False),
    Column("payment_provider", String(16), nullable=False),
    Column("status", String(16), nullable=False),
    Column("coach_response", String(600)),
    Column("created_at", Float, nullable=False),
    Column("responded_at", Float))

# Opt-in recognition uses event presence only. No wellness values or message text.
engagement_preferences = Table("engagement_preferences", metadata,
    Column("uid", String(128), primary_key=True),
    Column("alias", String(24)),
    Column("leaderboard_opt_in", Integer, nullable=False, default=0),
    Column("updated_at", Float, nullable=False))

engagement_events = Table("engagement_events", metadata,
    Column("id", String(32), primary_key=True),
    Column("actor_uid", String(128), nullable=False, index=True),
    Column("subject_client_uid", String(128), nullable=False, index=True),
    Column("kind", String(32), nullable=False),
    Column("source_id", String(32), nullable=False),
    Column("at", Float, nullable=False))
Index("uq_engagement_event_source", engagement_events.c.kind,
      engagement_events.c.source_id, unique=True)

# Audit detail may only carry these keys, and never health values (A18).
AUDIT_DETAIL_KEYS = {"scopes", "fields", "from_coach", "to_coach", "reason", "count",
                     "notice_version", "checkin_id", "draft_id", "code", "counts",
                     "filters", "removed", "via"}


def new_id():
    return uuid4().hex


# ── Identifiers shown to people ─────────────────────────────────────────────

def masked_ref(uid, prefix="Client"):
    """Stable, non-reversible reference for coach and client views. Never a raw UID."""
    secret = os.environ["PLATFORM_REF_SECRET"].encode()
    digest = hmac.new(secret, uid.encode(), hashlib.sha256).hexdigest().upper()
    return f"{prefix}-{digest[:8]}"


def pseudonym(uid):
    salt = os.environ["PLATFORM_AUDIT_SALT"].encode()
    return "deleted:" + hmac.new(salt, uid.encode(), hashlib.sha256).hexdigest()[:32]


# ── Audit ───────────────────────────────────────────────────────────────────

def write_audit(conn, actor_uid, actor_role, action, client_uid=None,
                outcome="allowed", detail=None, now=None):
    detail = detail or {}
    unknown = set(detail) - AUDIT_DETAIL_KEYS
    if unknown:
        raise ValueError(f"Audit detail keys not allowed: {sorted(unknown)}")
    event_id = new_id()
    conn.execute(insert(audit_events).values(
        id=event_id, at=now or time.time(), actor_uid=actor_uid, actor_role=actor_role,
        action=action, subject_client_ref=client_uid, outcome=outcome,
        detail=json.dumps(detail, sort_keys=True)))
    return event_id


# ── Setup and migration ─────────────────────────────────────────────────────

def init_platform(engine):
    metadata.create_all(engine)
    migrate_legacy(engine)
    seed_bootstrap(engine)


def seed_bootstrap(engine, now=None):
    """Create user rows for bootstrap admin/coach UIDs that have no row yet.

    Existing rows are never changed, so editing the environment cannot promote or
    demote an account that already exists. After first start, roles live in `users`.
    """
    now = now or time.time()
    admins = cfg.bootstrap_uids("WELLNESS_ADMIN_UIDS")
    coaches = [uid for uid in cfg.bootstrap_uids("WELLNESS_COACH_UIDS") if uid not in admins]
    with engine.begin() as conn:
        for uid, role in [(u, "admin") for u in admins] + [(u, "coach") for u in coaches]:
            if conn.execute(select(users.c.uid).where(users.c.uid == uid)).first():
                continue
            conn.execute(insert(users).values(uid=uid, role=role, status="active",
                                              created_at=now, is_test=0))
            if role == "coach":
                conn.execute(insert(coach_profiles).values(
                    coach_uid=uid, public_name="Coach", qualification_summary="",
                    capacity=cfg.settings()["D9_default_capacity"], accepting=1,
                    service_status="not_staffed"))
            write_audit(conn, "system", "system", f"bootstrap_{role}", now=now,
                        detail={"via": "environment"})


def _legacy(engine, name):
    if name not in inspect(engine).get_table_names():
        return None
    return Table(name, MetaData(), autoload_with=engine)


def migrate_legacy(engine, now=None):
    """Copy the earlier single-row coach tables into the new model exactly once.

    Old boolean consents become *revoked* version-0 consents, so nothing is shared
    until the client consents again under the field-level notice (A20).
    """
    now = now or time.time()
    with engine.begin() as conn:
        if conn.execute(select(platform_migrations.c.name).where(
                platform_migrations.c.name == "legacy_coach_v1")).first():
            return False
        conn.execute(insert(platform_migrations).values(name="legacy_coach_v1", applied_at=now))

    legacy_consents = _legacy(engine, "coach_consents")
    legacy_checkins = _legacy(engine, "coach_checkins")
    legacy_assignments = _legacy(engine, "coach_assignments")
    legacy_audit = _legacy(engine, "coach_audit")
    admins = set(cfg.bootstrap_uids("WELLNESS_ADMIN_UIDS"))
    coaches = set(cfg.bootstrap_uids("WELLNESS_COACH_UIDS")) - admins

    with engine.begin() as conn:
        def ensure_client(uid):
            if uid in admins or uid in coaches:
                return False
            if not conn.execute(select(users.c.uid).where(users.c.uid == uid)).first():
                conn.execute(insert(users).values(uid=uid, role="client", status="active",
                                                  created_at=now, is_test=0))
            return True

        if legacy_checkins is not None:
            for row in conn.execute(select(legacy_checkins)).mappings():
                if not ensure_client(row["client_uid"]):
                    continue
                stamp = row["updated_at"]
                conn.execute(insert(checkins).values(
                    id=new_id(), client_uid=row["client_uid"], submitted_at=stamp,
                    local_date=time.strftime("%Y-%m-%d", time.gmtime(stamp)), tz_offset_minutes=0,
                    sleep_hours=row["sleep_hours"], movement_minutes=row["movement_minutes"],
                    stress_1_5=row["stress"], source="self_reported", legacy=1))
        if legacy_consents is not None:
            for row in conn.execute(select(legacy_consents)).mappings():
                if not ensure_client(row["client_uid"]):
                    continue
                conn.execute(insert(consents).values(
                    id=new_id(), client_uid=row["client_uid"], version=0,
                    scopes=json.dumps(list(cfg.LEGACY_SCOPES) if row["shared"] else []),
                    notice_text_hash=cfg.notice_hash(cfg.LEGACY_NOTICE_TEXT),
                    granted_at=row["updated_at"], revoked_at=now))
        if legacy_assignments is not None:
            for row in conn.execute(select(legacy_assignments)).mappings():
                if row["coach_uid"] not in coaches or not ensure_client(row["client_uid"]):
                    continue
                conn.execute(insert(assignments).values(
                    id=new_id(), client_uid=row["client_uid"], coach_uid=row["coach_uid"],
                    assigned_at=row["assigned_at"], assigned_by="legacy_migration"))
        if legacy_audit is not None:
            for row in conn.execute(select(legacy_audit)).mappings():
                conn.execute(insert(audit_events).values(
                    id=new_id(), at=row["created_at"], actor_uid=row["actor_uid"],
                    actor_role="unknown", action="legacy_" + row["action"][:40],
                    subject_client_ref=row["client_uid"], detail="{}", outcome="allowed"))
        write_audit(conn, "system", "system", "migration_legacy_coach_v1", now=now)
    return True


# ── Consent helpers ─────────────────────────────────────────────────────────

def current_consent(conn, client_uid):
    row = conn.execute(select(consents).where(
        consents.c.client_uid == client_uid, consents.c.revoked_at.is_(None))
        .order_by(consents.c.granted_at.desc())).mappings().first()
    if row is None:
        return None
    return {**dict(row), "scopes": json.loads(row["scopes"])}


def shared_fields(consent):
    if not consent:
        return []
    return [field for field in cfg.FIELDS if f"coach_view:{field}" in consent["scopes"]]


def open_assignment(conn, client_uid):
    return conn.execute(select(assignments).where(
        assignments.c.client_uid == client_uid, assignments.c.ended_at.is_(None))).mappings().first()


def followup_days(conn):
    value = conn.execute(select(platform_settings.c.value).where(
        platform_settings.c.key == "followup_days")).scalar()
    return int(value) if value else cfg.settings()["D1_followup_days"]


def withdraw_drafts_outside_consent(conn, client_uid, consent, now=None):
    """D6/D7: drafts that rely on fields or AI consent the client withdrew are withdrawn."""
    now = now or time.time()
    fields = set(shared_fields(consent))
    ai_ok = bool(consent and "ai_draft" in consent["scopes"])
    withdrawn = 0
    rows = conn.execute(select(drafts.c.id, drafts.c.content).where(
        drafts.c.client_uid == client_uid,
        drafts.c.state.in_(("pending_review", "edited", "approved")))).all()
    for row in rows:
        cited = set(json.loads(row.content or "{}").get("_fields", []))
        if not ai_ok or not cited <= fields:
            conn.execute(update(drafts).where(drafts.c.id == row.id).values(
                state="withdrawn", state_changed_at=now, content="{}", coach_edit=None))
            withdrawn += 1
    return withdrawn


# ── Deletion ────────────────────────────────────────────────────────────────

def _withdraw_drafts_citing(conn, client_uid, checkin_ids, now):
    withdrawn = 0
    rows = conn.execute(select(drafts.c.id, drafts.c.input_checkin_ids).where(
        drafts.c.client_uid == client_uid,
        drafts.c.state.in_(("pending_review", "edited", "approved")))).all()
    for row in rows:
        if set(json.loads(row.input_checkin_ids)) & set(checkin_ids):
            conn.execute(update(drafts).where(drafts.c.id == row.id).values(
                state="withdrawn", state_changed_at=now, content="{}", coach_edit=None))
            withdrawn += 1
    return withdrawn


def soft_delete_checkins(conn, client_uid, checkin_ids=None, now=None):
    """Hide check-ins at once, withdraw drafts that cite them, purge after 30 days."""
    now = now or time.time()
    query = select(checkins.c.id, checkins.c.legacy).where(
        checkins.c.client_uid == client_uid, checkins.c.deleted_at.is_(None))
    if checkin_ids is not None:
        query = query.where(checkins.c.id.in_(checkin_ids))
    rows = conn.execute(query).all()
    ids = [row.id for row in rows]
    if not ids:
        return {"checkins": 0, "drafts_withdrawn": 0}
    conn.execute(update(checkins).where(checkins.c.id.in_(ids)).values(deleted_at=now))
    if any(row.legacy for row in rows):
        legacy = _legacy(conn.engine, "coach_checkins")
        if legacy is not None:
            conn.execute(delete(legacy).where(legacy.c.client_uid == client_uid))
    return {"checkins": len(ids), "drafts_withdrawn": _withdraw_drafts_citing(conn, client_uid, ids, now)}


def deletion_preview(conn, client_uid):
    def count(table, *where):
        return len(conn.execute(select(table.c[table.primary_key.columns.keys()[0]]).where(*where)).all())
    return {
        "removed": {
            "checkins": count(checkins, checkins.c.client_uid == client_uid),
            "wellness_preferences": count(wellness_profiles, wellness_profiles.c.client_uid == client_uid),
            "drafts": count(drafts, drafts.c.client_uid == client_uid),
            "coach_notes_about_you": count(coach_notes, coach_notes.c.client_uid == client_uid),
            "consent_records": count(consents, consents.c.client_uid == client_uid),
            "coach_assignments": count(assignments, assignments.c.client_uid == client_uid),
            "chess_games": count(chess_games, chess_games.c.client_uid == client_uid),
            "session_enquiries": count(session_enquiries, session_enquiries.c.client_uid == client_uid),
            "engagement_preferences": count(engagement_preferences, engagement_preferences.c.uid == client_uid),
            "engagement_events": count(engagement_events, engagement_events.c.subject_client_uid == client_uid),
            "cohort_memberships": count(cohort_members, cohort_members.c.client_uid == client_uid),
        },
        "kept": {
            "access_log": ("An access log of who did what and when is kept for "
                           f"{cfg.settings()['D5_audit_days']} days. Your account ID is replaced "
                           "with a code that cannot be traced back to you, and no health values are stored in it."),
        },
        "not_affected": "Personal tracking stored on your device is not changed by this.",
    }


def delete_account(conn, client_uid, now=None):
    """Remove everything about a client and pseudonymise their audit references (D5)."""
    now = now or time.time()
    preview = deletion_preview(conn, client_uid)["removed"]
    game_ids = select(chess_games.c.id).where(chess_games.c.client_uid == client_uid)
    conn.execute(delete(chess_moments).where(chess_moments.c.game_id.in_(game_ids)))
    conn.execute(delete(session_enquiries).where(session_enquiries.c.client_uid == client_uid))
    conn.execute(delete(engagement_events).where(engagement_events.c.subject_client_uid == client_uid))
    conn.execute(delete(engagement_preferences).where(engagement_preferences.c.uid == client_uid))
    for table in (checkins, drafts, consents, assignments, cohort_members, coach_reviews,
                  safety_flags, wellness_profiles, chess_games):
        conn.execute(delete(table).where(table.c.client_uid == client_uid))
    conn.execute(delete(coach_notes).where(coach_notes.c.client_uid == client_uid))
    for name in ("coach_checkins", "coach_consents", "coach_assignments", "coach_audit"):
        legacy = _legacy(conn.engine, name)
        if legacy is not None:
            conn.execute(delete(legacy).where(legacy.c.client_uid == client_uid))
    code = pseudonym(client_uid)
    conn.execute(update(audit_events).where(audit_events.c.subject_client_ref == client_uid)
                 .values(subject_client_ref=code))
    conn.execute(update(audit_events).where(audit_events.c.actor_uid == client_uid)
                 .values(actor_uid=code))
    conn.execute(delete(users).where(users.c.uid == client_uid))
    write_audit(conn, code, "client", "account_deleted", code, now=now,
                detail={"removed": preview})
    return preview


# ── Retention (callable jobs; no scheduler in this build) ───────────────────

def run_retention(engine, now=None):
    now = now or time.time()
    s = cfg.settings()
    day = 86400
    counts = {}
    with engine.begin() as conn:
        counts["drafts_expired"] = conn.execute(update(drafts).where(
            drafts.c.state.in_(("pending_review", "edited")), drafts.c.expires_at < now)
            .values(state="expired", state_changed_at=now, content="{}", coach_edit=None)).rowcount
        counts["drafts_rejected_deleted"] = conn.execute(delete(drafts).where(
            drafts.c.state == "rejected",
            drafts.c.state_changed_at < now - s["D3_draft_rejected_days"] * day)).rowcount
        # Approved drafts are kept while the assignment that produced them is open.
        stale = []
        for row in conn.execute(select(drafts.c.id, drafts.c.client_uid, drafts.c.coach_uid)
                                .where(drafts.c.state == "approved")).all():
            open_row = conn.execute(select(assignments.c.id).where(
                assignments.c.client_uid == row.client_uid,
                assignments.c.coach_uid == row.coach_uid,
                assignments.c.ended_at.is_(None))).first()
            if open_row:
                continue
            ended = conn.execute(select(assignments.c.ended_at).where(
                assignments.c.client_uid == row.client_uid,
                assignments.c.coach_uid == row.coach_uid)
                .order_by(assignments.c.ended_at.desc())).scalar()
            if ended is None or ended < now - s["D3_draft_after_unassign_days"] * day:
                stale.append(row.id)
        if stale:
            conn.execute(delete(drafts).where(drafts.c.id.in_(stale)))
        counts["drafts_approved_deleted"] = len(stale)
        counts["checkins_purged"] = conn.execute(delete(checkins).where(
            checkins.c.deleted_at.is_not(None),
            checkins.c.deleted_at < now - s["M1_checkin_purge_after_delete_days"] * day)).rowcount
        counts["audit_purged"] = conn.execute(delete(audit_events).where(
            audit_events.c.at < now - s["D5_audit_days"] * day)).rowcount
        write_audit(conn, "system", "system", "retention_run", now=now, detail={"counts": counts})
    return counts
