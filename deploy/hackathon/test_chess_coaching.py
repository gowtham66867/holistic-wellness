"""Chess coaching journey and its privacy boundaries."""

import chess_coaching
import platform_store as ps
from sqlalchemy import select
from test_platform_foundation import WS, as_user, assign, env  # noqa: F401

PGN = '[Event "Lesson"]\n[White "Student"]\n[Black "Opponent"]\n\n1. e4 e5 2. Nf3 Nc6 3. Bb5 a6 *'


def _import(e, pgn=PGN, previous=None):
    as_user(e, "alice")
    result = e.client.post(f"{WS}/chess/games", json={"pgn": pgn, "previous_game_id": previous})
    assert result.status_code == 200, result.text
    return result.json()["id"]


def test_chess_review_and_followup(env, monkeypatch):
    monkeypatch.setattr(chess_coaching, "store", lambda: env.db)
    game_id = _import(env)
    as_user(env, "coach-one")
    assert env.client.get(f"{WS}/chess/games").json()["games"] == []
    assign(env, "alice")
    as_user(env, "coach-one")
    assert env.client.get(f"{WS}/chess/games/{game_id}").status_code == 404
    as_user(env, "alice")
    assert env.client.put(f"{WS}/chess/games/{game_id}/sharing", json={"shared": True}).status_code == 200
    as_user(env, "coach-one")
    detail = env.client.get(f"{WS}/chess/games/{game_id}").json()
    assert detail["moves"][0]["san"] == "e4"
    assert detail["moves"][0]["fen_before"].startswith("rnbqkbnr/")
    moment = env.client.post(f"{WS}/chess/games/{game_id}/moments", json={
        "ply": 5, "question": "Why did you choose Bb5?"})
    assert moment.status_code == 200
    moment_id = moment.json()["id"]
    path = f"{WS}/chess/games/{game_id}/moments/{moment_id}"
    assert env.client.put(path + "/feedback", json={
        "feedback": "Look for the pinned knight", "practice_question": "What is Black's plan?"}).status_code == 409
    as_user(env, "alice")
    assert env.client.put(path + "/reasoning", json={
        "reasoning": "I wanted to pressure the knight."}).status_code == 200
    as_user(env, "coach-one")
    assert env.client.put(path + "/feedback", json={
        "feedback": "Good. Notice the center too.", "practice_question": "What could Black do next?"}).status_code == 200
    as_user(env, "alice")
    assert env.client.put(path + "/reasoning", json={"reasoning": "Changed my mind"}).status_code == 409
    assert env.client.put(path + "/practice", json={"answer": "Black could play a6."}).status_code == 200
    assert env.client.put(path + "/practice", json={"answer": "Black could play a6 with tempo."}).status_code == 200
    as_user(env, "coach-one")
    assert env.client.put(path + "/practice-review", json={"feedback": "Correct; explain the tempo."}).status_code == 200
    assert env.client.put(path + "/practice-review", json={"feedback": "Good revised review."}).status_code == 200
    with env.db.engine.connect() as conn:
        events = conn.execute(select(ps.engagement_events).where(
            ps.engagement_events.c.source_id == moment_id)).mappings().all()
        assert {event["kind"] for event in events} == {"chess_practice", "chess_coach_review"}
        assert len(events) == 2
    as_user(env, "alice")
    followup = _import(env, previous=game_id)
    assert env.client.put(f"{WS}/chess/games/{followup}/sharing", json={"shared": True}).status_code == 200
    as_user(env, "coach-one")
    assert env.client.put(f"{WS}/chess/games/{followup}/progress", json={
        "note": "Student identified the tempo more quickly in this game."}).status_code == 200
    assert "tempo" in env.client.get(f"{WS}/chess/games/{followup}").json()["progress_note"]
    as_user(env, "alice")
    assert env.client.delete(f"{WS}/chess/games/{game_id}").status_code == 200
    with env.db.engine.connect() as conn:
        assert conn.execute(select(ps.engagement_events).where(
            ps.engagement_events.c.source_id == moment_id)).all() == []


def test_chess_role_access_validation_and_deletion(env, monkeypatch):
    monkeypatch.setattr(chess_coaching, "store", lambda: env.db)
    as_user(env, "alice")
    assert env.client.post(f"{WS}/chess/games", json={"pgn": "not a game or legal PGN"}).status_code == 422
    game_id = _import(env)
    assign(env, "alice")
    as_user(env, "bob")
    assert env.client.get(f"{WS}/chess/games/{game_id}").status_code == 404
    as_user(env, "coach-two")
    assert env.client.get(f"{WS}/chess/games/{game_id}").status_code == 404
    as_user(env, "alice")
    env.client.put(f"{WS}/chess/games/{game_id}/sharing", json={"shared": True})
    as_user(env, "coach-two")
    assert env.client.get(f"{WS}/chess/games/{game_id}").status_code == 404
    as_user(env, "coach-one")
    assert env.client.post(f"{WS}/chess/games/{game_id}/moments", json={
        "ply": 100, "question": "What was the plan?"}).status_code == 422
    for ply in (1, 2, 3):
        assert env.client.post(f"{WS}/chess/games/{game_id}/moments", json={
            "ply": ply, "question": "What was the plan?"}).status_code == 200
    assert env.client.post(f"{WS}/chess/games/{game_id}/moments", json={
        "ply": 4, "question": "What was the plan?"}).status_code == 409
    as_user(env, "alice")
    assert env.client.put(f"{WS}/chess/games/{game_id}/sharing", json={"shared": False}).status_code == 200
    as_user(env, "coach-one")
    assert env.client.get(f"{WS}/chess/games/{game_id}").status_code == 404
    as_user(env, "alice")
    assert env.client.delete(f"{WS}/chess/games/{game_id}").status_code == 200
    assert env.client.get(f"{WS}/chess/games/{game_id}").status_code == 404
    as_user(env, "coach-one")
    assert env.client.get(f"{WS}/chess/games/{game_id}").status_code == 404


def test_account_deletion_removes_chess_games_and_moments(env, monkeypatch):
    monkeypatch.setattr(chess_coaching, "store", lambda: env.db)
    game_id = _import(env)
    with env.db.engine.begin() as conn:
        conn.execute(ps.chess_moments.insert().values(
            id=ps.new_id(), game_id=game_id, ply=1, question="What was your plan?", created_at=1))
        assert ps.deletion_preview(conn, "alice")["removed"]["chess_games"] == 1
        ps.delete_account(conn, "alice")
        assert conn.execute(select(ps.chess_games.c.id)).all() == []
        assert conn.execute(select(ps.chess_moments.c.id)).all() == []
