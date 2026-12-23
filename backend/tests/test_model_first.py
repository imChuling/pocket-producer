"""Opt-in cross-role retrieval must be independent of external model services."""

import asyncio
from unittest.mock import AsyncMock, MagicMock

import numpy as np
import pytest
from bson import ObjectId

from ranking import beat_sync
from ranking.schemas import RankRequest
from ranking.service import default_service


def music(seed):
    rng = np.random.default_rng(seed)
    x = np.zeros(431)
    x[rng.choice(425, 48, replace=False)] = 1
    notes = rng.integers(12, size=20).repeat(22)[:431]
    return beat_sync.Frames(
        np.eye(12)[notes].T, x, np.ones(431), np.arange(431) * 512 / 22050, 10.0
    )


def doc(seed, tags, vector):
    return {
        "_id": ObjectId(),
        "type": "audio",
        "tags": tags,
        "audio_url": "gs://test/clip",
        "status": "ready",
        "user_id": "u",
        "representations": {
            "beat_frames": beat_sync.encode_frames(music(seed)),
            "audio_semantic": {"vector": vector},
        },
    }


def test_mode_is_explicit_and_keeps_rules_default(monkeypatch):
    from api.pipeline.fusion_grouping import grouping_mode

    monkeypatch.setenv("POCKET_GROUPING_MODE", "hybrid")
    assert "cross-role-v1" not in [c["id"] for c in default_service().model_cards()]
    monkeypatch.setenv("POCKET_GROUPING_MODE", "model_first")
    assert grouping_mode() == "model_first"
    assert "cross-role-v1" in [c["id"] for c in default_service().model_cards()]
    assert RankRequest.model_fields["model_id"].default == "rules-v1"


def test_cross_role_beats_a_timbre_copy_and_keeps_raw_features_private():
    from ranking.cross_role import find_fits

    lead = doc(1, ["lead vocals"], [1.0, 0.0])
    copy = doc(1, ["vocals"], [1.0, 0.0])
    good = doc(1, ["piano"], [0.5, 0.5])
    bad = doc(3, ["guitar"], [1.0, 0.0])
    results = find_fits(lead, [copy, bad, good], [1, 1, 0, 0, 0])
    assert results[0]["id"] == str(good["_id"])
    assert all(row["id"] != str(copy["_id"]) for row in results)
    assert "representations" not in str(results) and "vector" not in str(results)
    assert "gs://" not in str(results)


def test_session_uses_grid_and_has_an_honest_fallback(monkeypatch):
    monkeypatch.setenv("POCKET_GROUPING_MODE", "model_first")
    service = default_service()
    beats = beat_sync.session_beats([beat_sync.Placement(music(1), 0, 10)], 120)
    request = RankRequest(
        model_id="cross-role-v1",
        session=dict(
            project_id="p",
            playhead_seconds=0,
            track_count=1,
            bpm=120,
            region_audio_embeddings=[[1.0, 0.0]],
            context_tags=["lead vocals"],
            session_beats=beats,
        ),
        candidates=[
            dict(
                fragment_id=str(i),
                audio_embedding=[1.0, 0.0],
                tags=[tag],
                duration_seconds=10,
                audio_url="x",
                created_at_iso="2026-01-01",
                beat_frames=beat_sync.encode_frames(music(i)),
            )
            for i, tag in [(2, "guitar"), (1, "piano"), (3, "vocals")]
        ],
    )
    response = service.rank(request)
    assert response.model_id == "cross-role-v1" and not response.fallback_used
    assert response.candidates[0].fragment_id == "1"
    assert response.candidates[0].signals and response.signal_names
    assert len(response.candidates[0].signals) == len(response.signal_names)
    request.session.session_beats = None
    assert service.rank(request).fallback_used


def test_model_first_capture_never_requires_a_text_model(monkeypatch):
    from api.pipeline import processing
    from tools.recording import Recording

    monkeypatch.setenv("POCKET_GROUPING_MODE", "model_first")
    monkeypatch.setenv("POCKET_ENABLE_CLAP", "0")
    db = MagicMock()
    monkeypatch.setattr(processing, "get_db", lambda: db)
    monkeypatch.setattr(Recording, "evidence", lambda _: None)
    monkeypatch.setattr(
        "tools.audio_features.extract_audio_features",
        AsyncMock(return_value={"bpm": 91, "estimated_key": "D"}),
    )
    for name in [
        "api.pipeline.processing.tag_fragment_direct",
        "tools.embedding.generate_embedding",
        "api.pipeline.processing.memory_and_project",
    ]:
        monkeypatch.setattr(name, AsyncMock(side_effect=lambda *a, **k: pytest.fail(name)))
    save = MagicMock(return_value=True)
    monkeypatch.setattr(processing, "save_analysis_fields", save)
    asyncio.run(
        processing.process_fragment_background("u", str(ObjectId()), "gs://test/file", None)
    )
    result = save.call_args.args[-1]
    assert result["status"] == "ready" and not result["grouping_pending"]
    assert result["bpm"] == 91 and result["key"] == "D" and not result["emotions"]


def test_notes_never_detach_existing_projects_in_experiment(monkeypatch):
    from api.pipeline import grouping

    monkeypatch.setenv("POCKET_GROUPING_MODE", "model_first")
    db = MagicMock()
    asyncio.run(grouping.memory_and_project(db, "u", str(ObjectId()), [1.0], 0))
    assert not db.mock_calls


def test_unknown_is_not_called_backing_and_a_free_slot_remains():
    from ranking.cross_role import find_fits

    query = doc(1, [], [1.0, 0.0])
    near = doc(1, [], [1.0, 0.0])
    voices = [dict(doc(i, ["vocal"], [0.0, 1.0]), role_hint="vocal") for i in (5, 6, 7)]
    results = find_fits(query, [near, *voices], [1, 1, 0, 0, 0])
    assert [r["role"] for r in results] == ["voice", "voice", None]
    assert not any(r["complement"] for r in results)
    assert results[2]["id"] == str(near["_id"])
    assert find_fits(query, [near], [1, 1, 0, 0, 0])[0]["id"] == str(near["_id"])


def test_hand_corrected_hint_and_unusable_audio():
    from ranking.cross_role import find_fits, role

    lead = dict(doc(1, [], [1.0, 0.0]), role_hint="vocal", user_edited_fields=["tags"])
    assert role(lead) is None
    lead["tags"] = ["piano"]
    assert role(lead) == "backing"
    bad = doc(1, ["lead vocals"], [0.0, 0.0])
    no_frames = doc(1, [], [1.0, 0.0])
    no_frames["representations"].pop("beat_frames")
    assert not find_fits(lead, [bad, no_frames], [1, 1, 0, 0, 0])


def test_summary_and_intent_cannot_invent_measured_music_in_experiment(monkeypatch):
    from api.pipeline import processing
    from ranking.intent import apply_parsed_intent

    monkeypatch.setenv("POCKET_GROUPING_MODE", "model_first")
    db = MagicMock()
    monkeypatch.setattr(processing, "get_db", lambda: db)
    monkeypatch.setattr("tools.edit_context.user_edit_context", lambda *args: "")
    tagger = AsyncMock(
        return_value={
            "title": "Rain",
            "themes": ["rain"],
            "key": "C",
            "bpm": 99,
            "structure_hint": "verse",
            "suggestion": "Move this take",
            "potential": "high",
        }
    )
    monkeypatch.setattr(processing, "tag_fragment_direct", tagger)
    save = MagicMock(return_value=True)
    monkeypatch.setattr(processing, "save_analysis_fields", save)
    asyncio.run(processing.process_fragment_background("u", str(ObjectId()), None, "rain"))
    fields = save.call_args.args[-1]
    assert fields["themes"] == ["rain"]
    for key in ("key", "bpm", "structure_hint", "suggestion", "potential"):
        assert fields[key] is None
    request = RankRequest(
        model_id="cross-role-v1",
        session={
            "project_id": "p",
            "track_count": 1,
            "playhead_seconds": 0,
            "parsed_intent": {"bpm": 100, "key": "G", "tags": ["warm"]},
        },
        candidates=[],
    )
    session = apply_parsed_intent(request).session
    assert session.key is None and session.bpm is None and "warm" in session.text_intent


def test_late_probe_and_legacy_text_cannot_vote_against_creator():
    from api.pipeline.music_fits import retrieval_input

    doc_in = dict(
        doc(1, ["piano"], [1.0, 0.0]),
        key="G",
        bpm=156,
        audio_features={"estimated_key": "F", "estimated_mode": "minor", "bpm": None},
    )
    result = retrieval_input(doc_in, lambda vector: "vocal")
    assert result["tags"] == ["vocal"] and result["role_hint"] == "vocal"
    assert result["bpm"] is None and result["key"] == "Fm"
    assert doc_in["tags"] == ["piano"]
    doc_in["user_edited_fields"] = ["tags"]
    manual = retrieval_input(doc_in, lambda _: pytest.fail("Do not reinterpret hand labels"))
    assert manual["tags"] == ["piano"] and manual["role_hint"] is None
