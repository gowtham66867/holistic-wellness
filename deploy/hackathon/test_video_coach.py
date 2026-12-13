"""Guardrails for private multi-sport video review."""

import io
import os
import json
from types import SimpleNamespace
import pytest

import video_coach
from test_platform_foundation import WS, as_user, env  # noqa: F401


@pytest.mark.parametrize("duration,stamp,valid", [("15s", 12, True), ("901s", 12, False), (None, 0, False), ("NaNs", 0, False), ("15s", 16, False)])
def test_sdk_metadata_and_timestamp_bounds(monkeypatch, duration, stamp, valid):
    import main
    from google.genai.types import File
    uploaded = File(name="files/test", uri="test", mime_type="video/mp4", state="ACTIVE",
                    video_metadata={"videoDuration": duration})
    deleted = []
    client = SimpleNamespace(files=SimpleNamespace(upload=lambda **kwargs: uploaded,
        delete=lambda **kwargs: deleted.append(kwargs["name"])), models=SimpleNamespace(
        generate_content=lambda **kwargs: SimpleNamespace(text=json.dumps({"summary": "Passing drill.",
            "observations": [{"timestamp_seconds": stamp, "observation": "A pass is visible.", "confidence": "clear"}],
            "drills": [], "limitations": ["One camera angle."]}))))
    monkeypatch.setattr(main, "get_client", lambda: client)
    monkeypatch.setenv("GEMINI_MODEL", "test-model")
    if valid:
        assert video_coach._analyze("test", "video/mp4", "football", "", "")["summary"]
    else:
        with pytest.raises(ValueError):
            video_coach._analyze("test", "video/mp4", "football", "", "")
    assert deleted == ["files/test"]


def test_video_coach_rejects_unsupported_media_and_sport(env, monkeypatch):
    monkeypatch.setattr(video_coach, "store", lambda: env.db)
    as_user(env, "alice")
    base = f"{WS}/video-coach"
    unsupported = env.client.post(base, files={"video": ("clip.txt", b"x" * 2048, "text/plain")},
                                  data={"sport": "tennis", "consent": "true"})
    assert unsupported.status_code == 415
    invalid_sport = env.client.post(base, files={"video": ("clip.mp4", b"x" * 2048, "video/mp4")},
                                    data={"sport": "boxing", "consent": "true"})
    assert invalid_sport.status_code == 422


def test_video_coach_refuses_free_tier_before_provider(env, monkeypatch):
    monkeypatch.setattr(video_coach, "store", lambda: env.db)
    as_user(env, "alice")
    response = env.client.post(f"{WS}/video-coach", files={
        "video": ("clip.mp4", io.BytesIO(b"x" * 2048), "video/mp4")},
        data={"sport": "tennis", "consent": "true"})
    assert response.status_code == 403


def test_video_coach_returns_bounded_review_and_removes_upload(env, monkeypatch):
    monkeypatch.setattr(video_coach, "store", lambda: env.db)
    monkeypatch.setattr(env.db, "plan_id", lambda uid: "plus")
    monkeypatch.setattr(env.db, "reserve", lambda uid, kind, limit: True)
    monkeypatch.setattr(video_coach, "consume", lambda uid, kind: None)
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("GEMINI_MODEL", "test-model")
    paths = []

    def fake_analyze(path, mime, sport, goal, pgn):
        paths.append(path)
        assert os.path.exists(path) and sport == "football" and goal == "passing"
        return {"summary": "A short passing drill is visible.", "observations": [
            {"timestamp_seconds": 12, "observation": "The player receives the ball.",
             "confidence": "clear"}], "drills": ["Try a slow first-touch drill."],
             "limitations": ["Camera angle obscures foot placement."]}

    monkeypatch.setattr(video_coach, "_analyze", fake_analyze)
    as_user(env, "alice")
    assert env.client.put(f"{WS}/age", json={"confirmed_18_or_over": True}).status_code == 200
    response = env.client.post(f"{WS}/video-coach", files={
        "video": ("clip.mp4", b"x" * 2048, "video/mp4")},
        data={"sport": "football", "goal": "passing", "consent": "true"})
    assert response.status_code == 200, response.text
    assert response.json()["stored"] is False
    assert response.json()["observations"][0]["timestamp_seconds"] == 12
    assert paths and not os.path.exists(paths[0])
