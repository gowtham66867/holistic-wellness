"""Coach-led chess review. Positions come from validated PGN, never invented analysis."""

import io
import json
import time

import chess.pgn
from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field
from sqlalchemy import delete, insert, select, update

import platform_store as ps
from platform_auth import authorize, current_actor
from premium_api import StrictModel, store

router = APIRouter(prefix="/api/v1/workspace/chess", tags=["chess coaching"])


class GameImport(StrictModel):
    pgn: str = Field(min_length=10, max_length=50000)
    previous_game_id: str | None = None


class Sharing(StrictModel):
    shared: bool


class MomentCreate(StrictModel):
    ply: int = Field(ge=1)
    question: str = Field(min_length=5, max_length=500)


class Reasoning(StrictModel):
    reasoning: str = Field(min_length=2, max_length=1200)


class Feedback(StrictModel):
    feedback: str = Field(min_length=2, max_length=1200)
    practice_question: str = Field(min_length=5, max_length=500)


class PracticeAnswer(StrictModel):
    answer: str = Field(min_length=2, max_length=1200)


class PracticeReview(StrictModel):
    feedback: str = Field(min_length=2, max_length=1200)


class Progress(StrictModel):
    note: str = Field(min_length=5, max_length=1000)


def _parse_game(pgn):
    stream = io.StringIO(pgn)
    game = chess.pgn.read_game(stream)
    if game is None or game.errors or chess.pgn.read_game(stream) is not None:
        raise HTTPException(422, "Provide one valid PGN game with legal moves.")
    board = game.board()
    moves = []
    for ply, move in enumerate(game.mainline_moves(), start=1):
        if ply > 400:
            raise HTTPException(422, "Games are limited to 400 half-moves.")
        san = board.san(move)
        moves.append({"ply": ply, "move_number": board.fullmove_number,
                      "side": "White" if board.turn else "Black", "san": san,
                      "fen_before": board.fen()})
        board.push(move)
    if not moves:
        raise HTTPException(422, "The PGN must include at least one move.")
    white = game.headers.get("White", "White")[:45]
    black = game.headers.get("Black", "Black")[:45]
    title = f"{white} vs {black}" if white != "?" or black != "?" else "Imported game"
    return title, moves


def _game(conn, game_id, actor):
    row = conn.execute(select(ps.chess_games).where(ps.chess_games.c.id == game_id)).mappings().first()
    if not row:
        raise HTTPException(404, "Game not found.")
    if actor.role == "client" and row["client_uid"] == actor.uid:
        return row
    if actor.role == "coach" and row["shared"]:
        assignment = ps.open_assignment(conn, row["client_uid"])
        if assignment and assignment["coach_uid"] == actor.uid:
            return row
    raise HTTPException(404, "Game not found.")


def _moment(conn, game_id, moment_id):
    row = conn.execute(select(ps.chess_moments).where(
        ps.chess_moments.c.id == moment_id,
        ps.chess_moments.c.game_id == game_id)).mappings().first()
    if not row:
        raise HTTPException(404, "Moment not found.")
    return row


def _auth(actor):
    authorize(actor, "chess.client" if actor.role == "client" else "chess.coach")


def _summary(row):
    return {"id": row["id"], "title": row["title"], "previous_game_id": row["previous_game_id"],
            "shared": bool(row["shared"]), "progress_note": row["progress_note"],
            "created_at": row["created_at"],
            "client_ref": ps.masked_ref(row["client_uid"]) if row["shared"] else None}


@router.get("/games")
def list_games(actor=Depends(current_actor)):
    _auth(actor)
    with store().engine.connect() as conn:
        if actor.role == "client":
            rows = conn.execute(select(ps.chess_games).where(
                ps.chess_games.c.client_uid == actor.uid).order_by(
                ps.chess_games.c.created_at.desc())).mappings().all()
        else:
            rows = conn.execute(select(ps.chess_games).join(
                ps.assignments, ps.assignments.c.client_uid == ps.chess_games.c.client_uid).where(
                ps.assignments.c.coach_uid == actor.uid,
                ps.assignments.c.ended_at.is_(None), ps.chess_games.c.shared == 1).order_by(
                ps.chess_games.c.created_at.desc())).mappings().all()
    return {"games": [_summary(row) for row in rows]}


@router.post("/games")
def import_game(payload: GameImport, actor=Depends(current_actor)):
    authorize(actor, "chess.client")
    title, moves = _parse_game(payload.pgn)
    game_id = ps.new_id()
    with store().engine.begin() as conn:
        if payload.previous_game_id:
            previous = _game(conn, payload.previous_game_id, actor)
            if previous["client_uid"] != actor.uid:
                raise HTTPException(404, "Previous game not found.")
        conn.execute(insert(ps.chess_games).values(
            id=game_id, client_uid=actor.uid, title=title, pgn=payload.pgn,
            moves=json.dumps(moves), previous_game_id=payload.previous_game_id,
            shared=0, created_at=time.time()))
    return {"id": game_id, "title": title, "move_count": len(moves), "shared": False}


@router.get("/games/{game_id}")
def game_detail(game_id: str, actor=Depends(current_actor)):
    _auth(actor)
    with store().engine.connect() as conn:
        game = _game(conn, game_id, actor)
        moments = conn.execute(select(ps.chess_moments).where(
            ps.chess_moments.c.game_id == game_id).order_by(ps.chess_moments.c.ply)).mappings().all()
    result = _summary(game)
    result["moves"] = json.loads(game["moves"])
    result["moments"] = [{k: row[k] for k in ("id", "ply", "question", "reasoning", "feedback",
                                                "practice_question", "practice_answer", "practice_feedback")}
                         for row in moments]
    return result


@router.put("/games/{game_id}/sharing")
def set_sharing(game_id: str, payload: Sharing, actor=Depends(current_actor)):
    authorize(actor, "chess.client")
    with store().engine.begin() as conn:
        _game(conn, game_id, actor)
        conn.execute(update(ps.chess_games).where(ps.chess_games.c.id == game_id).values(
            shared=int(payload.shared)))
    return {"shared": payload.shared}


@router.delete("/games/{game_id}")
def delete_game(game_id: str, actor=Depends(current_actor)):
    authorize(actor, "chess.client")
    with store().engine.begin() as conn:
        _game(conn, game_id, actor)
        moment_ids = select(ps.chess_moments.c.id).where(ps.chess_moments.c.game_id == game_id)
        conn.execute(delete(ps.engagement_events).where(
            ps.engagement_events.c.source_id.in_(moment_ids)))
        conn.execute(delete(ps.chess_moments).where(ps.chess_moments.c.game_id == game_id))
        conn.execute(delete(ps.chess_games).where(ps.chess_games.c.id == game_id))
        conn.execute(update(ps.chess_games).where(ps.chess_games.c.previous_game_id == game_id).values(
            previous_game_id=None))
    return {"deleted": True}


@router.post("/games/{game_id}/moments")
def add_moment(game_id: str, payload: MomentCreate, actor=Depends(current_actor)):
    authorize(actor, "chess.coach")
    with store().engine.begin() as conn:
        game = _game(conn, game_id, actor)
        moves = json.loads(game["moves"])
        if payload.ply > len(moves):
            raise HTTPException(422, "Choose a move from this game.")
        existing = conn.execute(select(ps.chess_moments.c.ply).where(
            ps.chess_moments.c.game_id == game_id)).all()
        if len(existing) >= 3:
            raise HTTPException(409, "This review already has three teachable moments.")
        if any(row.ply == payload.ply for row in existing):
            raise HTTPException(409, "That move is already selected.")
        moment_id = ps.new_id()
        conn.execute(insert(ps.chess_moments).values(
            id=moment_id, game_id=game_id, ply=payload.ply,
            question=payload.question.strip(), created_at=time.time()))
    return {"id": moment_id, "ply": payload.ply}


@router.put("/games/{game_id}/moments/{moment_id}/reasoning")
def save_reasoning(game_id: str, moment_id: str, payload: Reasoning, actor=Depends(current_actor)):
    authorize(actor, "chess.client")
    with store().engine.begin() as conn:
        _game(conn, game_id, actor)
        moment = _moment(conn, game_id, moment_id)
        if moment["feedback"]:
            raise HTTPException(409, "Reasoning is locked after coach feedback.")
        conn.execute(update(ps.chess_moments).where(ps.chess_moments.c.id == moment_id).values(
            reasoning=payload.reasoning.strip()))
    return {"saved": True}


@router.put("/games/{game_id}/moments/{moment_id}/feedback")
def save_feedback(game_id: str, moment_id: str, payload: Feedback, actor=Depends(current_actor)):
    authorize(actor, "chess.coach")
    with store().engine.begin() as conn:
        _game(conn, game_id, actor)
        moment = _moment(conn, game_id, moment_id)
        if not moment["reasoning"]:
            raise HTTPException(409, "Wait for the student's reasoning before feedback.")
        conn.execute(update(ps.chess_moments).where(ps.chess_moments.c.id == moment_id).values(
            feedback=payload.feedback.strip(), practice_question=payload.practice_question.strip()))
    return {"saved": True}


@router.put("/games/{game_id}/moments/{moment_id}/practice")
def save_practice(game_id: str, moment_id: str, payload: PracticeAnswer, actor=Depends(current_actor)):
    authorize(actor, "chess.client")
    with store().engine.begin() as conn:
        game = _game(conn, game_id, actor)
        moment = _moment(conn, game_id, moment_id)
        if not moment["practice_question"]:
            raise HTTPException(409, "Practice is not ready yet.")
        if moment["practice_feedback"]:
            raise HTTPException(409, "Practice is locked after coach review.")
        if moment["practice_answer"]:
            conn.execute(update(ps.chess_moments).where(ps.chess_moments.c.id == moment_id).values(
                practice_answer=payload.answer.strip()))
        else:
            saved = conn.execute(update(ps.chess_moments).where(
                ps.chess_moments.c.id == moment_id,
                ps.chess_moments.c.practice_answer.is_(None)).values(
                practice_answer=payload.answer.strip()))
            if saved.rowcount:
                conn.execute(insert(ps.engagement_events).values(
                    id=ps.new_id(), actor_uid=actor.uid, subject_client_uid=game["client_uid"],
                    kind="chess_practice", source_id=moment_id, at=time.time()))
    return {"saved": True}


@router.put("/games/{game_id}/moments/{moment_id}/practice-review")
def review_practice(game_id: str, moment_id: str, payload: PracticeReview, actor=Depends(current_actor)):
    authorize(actor, "chess.coach")
    with store().engine.begin() as conn:
        game = _game(conn, game_id, actor)
        moment = _moment(conn, game_id, moment_id)
        if not moment["practice_answer"]:
            raise HTTPException(409, "Wait for the student's practice answer.")
        if moment["practice_feedback"]:
            conn.execute(update(ps.chess_moments).where(ps.chess_moments.c.id == moment_id).values(
                practice_feedback=payload.feedback.strip()))
        else:
            saved = conn.execute(update(ps.chess_moments).where(
                ps.chess_moments.c.id == moment_id,
                ps.chess_moments.c.practice_feedback.is_(None)).values(
                practice_feedback=payload.feedback.strip()))
            if saved.rowcount:
                conn.execute(insert(ps.engagement_events).values(
                    id=ps.new_id(), actor_uid=actor.uid, subject_client_uid=game["client_uid"],
                    kind="chess_coach_review", source_id=moment_id, at=time.time()))
    return {"saved": True}


@router.put("/games/{game_id}/progress")
def record_progress(game_id: str, payload: Progress, actor=Depends(current_actor)):
    authorize(actor, "chess.coach")
    with store().engine.begin() as conn:
        game = _game(conn, game_id, actor)
        if not game["previous_game_id"]:
            raise HTTPException(409, "Link a follow-up game before recording progress.")
        conn.execute(update(ps.chess_games).where(ps.chess_games.c.id == game_id).values(
            progress_note=payload.note.strip()))
    return {"saved": True}
