"""Opt-in recognition with caps, privacy threshold and deletion."""

import json

import engagement
import platform_store as ps
from sqlalchemy import insert, select, update

from test_platform_foundation import WS, as_user, checkin, env  # noqa: F401


def test_client_weekly_caps_and_deletion(env, monkeypatch):
    monkeypatch.setattr(engagement, "store", lambda: env.db)
    checkin(env, "alice")
    start, end, _ = engagement._week()
    with env.db.engine.begin() as conn:
        for i, day_offset in enumerate((0, 0, 1, 2, 3, 4)):
            conn.execute(insert(ps.checkins).values(
                id=ps.new_id(), client_uid="alice", submitted_at=start + 7200 + day_offset * 86400,
                local_date="2026-12-14", tz_offset_minutes=0,
                source="self_reported"))
        for i in range(4):
            conn.execute(insert(ps.engagement_events).values(
                id=ps.new_id(), actor_uid="alice", subject_client_uid="alice",
                kind="chess_practice", source_id=ps.new_id(), at=start + 9000 + i))
    as_user(env, "alice")
    result = env.client.get(f"{WS}/engagement/me").json()
    assert result["points"] == 60
    assert result["checkin_days"] >= 3
    assert result["guided_practices"] == 4
    assert all(b["earned"] for b in result["badges"])
    assert "sleep" not in json.dumps(result)
    assert env.client.put(f"{WS}/engagement/preferences", json={
        "opt_in": True, "alias": "RookRunner"}).status_code == 200
    with env.db.engine.begin() as conn:
        assert ps.deletion_preview(conn, "alice")["removed"]["engagement_events"] == 4
        ps.delete_account(conn, "alice")
        assert conn.execute(select(ps.engagement_events.c.id)).all() == []
        assert conn.execute(select(ps.engagement_preferences.c.uid)).all() == []


def test_board_is_opt_in_k_anonymous_and_excludes_test_accounts(env, monkeypatch):
    monkeypatch.setattr(engagement, "store", lambda: env.db)
    for index in range(4):
        uid = f"member-{index}"
        as_user(env, uid)
        assert env.client.put(f"{WS}/engagement/preferences", json={
            "opt_in": True, "alias": f"Player {index}"}).status_code == 200
    hidden = env.client.get(f"{WS}/engagement/leaderboard").json()
    assert hidden["available"] is False and hidden["leaders"] == []
    as_user(env, "member-4")
    assert env.client.put(f"{WS}/engagement/preferences", json={
        "opt_in": True, "alias": "Player 4"}).status_code == 200
    assert len(env.client.get(f"{WS}/engagement/me").json()["goals"]) == 1
    board = env.client.get(f"{WS}/engagement/leaderboard").json()
    assert board["available"] is True and len(board["leaders"]) == 5
    assert "member-" not in json.dumps(board)
    assert env.client.put(f"{WS}/engagement/preferences", json={
        "opt_in": False}).status_code == 200
    assert env.client.get(f"{WS}/engagement/leaderboard").json()["leaders"] == []
    as_user(env, "member-4")
    env.client.put(f"{WS}/engagement/preferences", json={"opt_in": True, "alias": "Player 4"})
    with env.db.engine.begin() as conn:
        conn.execute(update(ps.users).where(ps.users.c.uid == "member-0").values(is_test=1))
    assert env.client.get(f"{WS}/engagement/leaderboard").json()["leaders"] == []


def test_coach_leadership_counts_distinct_clients_not_repeated_clicks(env, monkeypatch):
    monkeypatch.setattr(engagement, "store", lambda: env.db)
    start, _, _ = engagement._week()
    with env.db.engine.begin() as conn:
        for _ in range(3):
            conn.execute(insert(ps.coach_reviews).values(
                id=ps.new_id(), coach_uid="coach-one", client_uid="alice", at=start + 3600))
        conn.execute(insert(ps.engagement_events).values(
            id=ps.new_id(), actor_uid="coach-one", subject_client_uid="alice",
            kind="chess_coach_review", source_id=ps.new_id(), at=start + 3600))
    as_user(env, "coach-one")
    result = env.client.get(f"{WS}/engagement/me").json()
    assert result["clients_reviewed"] == 1
    assert result["practice_reviews"] == 1
    assert result["milestones"][1]["earned"] is True
    assert env.client.get(f"{WS}/engagement/leaderboard").status_code == 403
