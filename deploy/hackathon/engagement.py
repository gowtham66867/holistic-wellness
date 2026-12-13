"""Optional weekly recognition for clients and private leadership milestones for coaches."""

import time
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field, model_validator
from sqlalchemy import insert, select, update

import platform_store as ps
from platform_auth import authorize, current_actor
from premium_api import StrictModel, store

router = APIRouter(prefix="/api/v1/workspace/engagement", tags=["engagement"])


class BoardPreference(StrictModel):
    opt_in: bool
    alias: str | None = Field(default=None, pattern=r"^[A-Za-z0-9 _-]{3,24}$")

    @model_validator(mode="after")
    def needs_alias(self):
        if self.opt_in and not (self.alias or "").strip():
            raise ValueError("Choose a board alias before opting in.")
        return self


def _week():
    now = datetime.now(timezone.utc)
    start = (now - timedelta(days=now.weekday())).replace(
        hour=0, minute=0, second=0, microsecond=0)
    return start.timestamp(), (start + timedelta(days=7)).timestamp(), start.date().isoformat()


def _client_scores(conn, uids, start, end):
    if not uids:
        return {}
    days = {uid: set() for uid in uids}
    practices = {uid: set() for uid in uids}
    for row in conn.execute(select(ps.checkins.c.client_uid, ps.checkins.c.submitted_at).where(
        ps.checkins.c.client_uid.in_(uids), ps.checkins.c.submitted_at >= start,
        ps.checkins.c.submitted_at < end, ps.checkins.c.deleted_at.is_(None))):
        days[row.client_uid].add(datetime.fromtimestamp(row.submitted_at, timezone.utc).date())
    for row in conn.execute(select(ps.engagement_events.c.actor_uid,
                                   ps.engagement_events.c.source_id).where(
        ps.engagement_events.c.actor_uid.in_(uids),
        ps.engagement_events.c.kind == "chess_practice",
        ps.engagement_events.c.at >= start, ps.engagement_events.c.at < end)):
        practices[row.actor_uid].add(row.source_id)
    return {uid: {"checkin_days": len(days[uid]), "guided_practices": len(practices[uid]),
                  "points": min(3, len(days[uid])) * 10 + min(2, len(practices[uid])) * 15}
            for uid in uids}


def _coach_progress(conn, uid, start, end):
    clients = {row.client_uid for row in conn.execute(select(ps.coach_reviews.c.client_uid).where(
        ps.coach_reviews.c.coach_uid == uid, ps.coach_reviews.c.at >= start,
        ps.coach_reviews.c.at < end))}
    practices = {row.source_id for row in conn.execute(select(ps.engagement_events.c.source_id).where(
        ps.engagement_events.c.actor_uid == uid,
        ps.engagement_events.c.kind == "chess_coach_review",
        ps.engagement_events.c.at >= start, ps.engagement_events.c.at < end))}
    replies = conn.execute(select(ps.session_enquiries.c.id).where(
        ps.session_enquiries.c.coach_uid == uid,
        ps.session_enquiries.c.responded_at >= start,
        ps.session_enquiries.c.responded_at < end)).all()
    count = len(replies)
    return {"clients_reviewed": len(clients), "practice_reviews": len(practices),
            "enquiries_answered": count,
            "milestones": [
                {"label": "Steady guide", "earned": len(clients) >= 3, "current": min(3, len(clients)), "target": 3},
                {"label": "Practice guide", "earned": len(practices) >= 1, "current": min(1, len(practices)), "target": 1},
                {"label": "Responsive coach", "earned": count >= 3, "current": min(3, count), "target": 3},
            ]}


@router.get("/me")
def my_progress(actor=Depends(current_actor)):
    if actor.role not in ("client", "coach"):
        raise HTTPException(403, "Not available to this account.")
    authorize(actor, "engagement.client" if actor.role == "client" else "engagement.coach")
    start, end, week_start = _week()
    with store().engine.connect() as conn:
        if actor.role == "coach":
            result = _coach_progress(conn, actor.uid, start, end)
            return {"role": "coach", "week_start_utc": week_start, **result}
        result = _client_scores(conn, [actor.uid], start, end)[actor.uid]
        pref = conn.execute(select(ps.engagement_preferences).where(
            ps.engagement_preferences.c.uid == actor.uid)).mappings().first()
        practice_available = bool(conn.execute(select(ps.chess_moments.c.id).join(
            ps.chess_games, ps.chess_games.c.id == ps.chess_moments.c.game_id).where(
            ps.chess_games.c.client_uid == actor.uid,
            ps.chess_moments.c.practice_question.is_not(None)).limit(1)).first())
    goals = [{"label": "Check in on three days", "current": min(3, result["checkin_days"]), "target": 3}]
    if practice_available or result["guided_practices"]:
        goals.append({"label": "Complete two guided practices",
                      "current": min(2, result["guided_practices"]), "target": 2})
    return {"role": "client", "week_start_utc": week_start, **result,
            "goals": goals,
            "badges": [
                {"label": "First step", "earned": result["checkin_days"] >= 1},
                {"label": "Three-day rhythm", "earned": result["checkin_days"] >= 3},
                {"label": "Practice finisher", "earned": result["guided_practices"] >= 1},
            ],
            "leaderboard_opt_in": bool(pref and pref["leaderboard_opt_in"]),
            "alias": pref["alias"] if pref else None}


@router.put("/preferences")
def set_preferences(payload: BoardPreference, actor=Depends(current_actor)):
    authorize(actor, "engagement.client")
    alias = payload.alias.strip() if payload.opt_in and payload.alias else None
    now = time.time()
    with store().engine.begin() as conn:
        existing = conn.execute(select(ps.engagement_preferences.c.uid).where(
            ps.engagement_preferences.c.uid == actor.uid)).first()
        if existing:
            conn.execute(update(ps.engagement_preferences).where(
                ps.engagement_preferences.c.uid == actor.uid).values(
                alias=alias, leaderboard_opt_in=int(payload.opt_in), updated_at=now))
        else:
            conn.execute(insert(ps.engagement_preferences).values(
                uid=actor.uid, alias=alias, leaderboard_opt_in=int(payload.opt_in),
                updated_at=now))
    return {"leaderboard_opt_in": payload.opt_in, "alias": alias}


@router.get("/leaderboard")
def leaderboard(actor=Depends(current_actor)):
    authorize(actor, "engagement.client")
    start, end, week_start = _week()
    with store().engine.connect() as conn:
        rows = conn.execute(select(ps.engagement_preferences.c.uid,
                                   ps.engagement_preferences.c.alias).join(
            ps.users, ps.users.c.uid == ps.engagement_preferences.c.uid).where(
            ps.engagement_preferences.c.leaderboard_opt_in == 1,
            ps.users.c.role == "client", ps.users.c.status == "active",
            ps.users.c.is_test == 0)).all()
        if len(rows) < 5:
            return {"available": False, "week_start_utc": week_start,
                    "minimum_participants": 5, "participants": len(rows), "leaders": []}
        scores = _client_scores(conn, [row.uid for row in rows], start, end)
    leaders = sorted(({"alias": row.alias, "points": scores[row.uid]["points"]}
                      for row in rows), key=lambda item: (-item["points"], item["alias"].lower()))
    return {"available": True, "week_start_utc": week_start,
            "minimum_participants": 5, "participants": len(rows), "leaders": leaders[:20]}
