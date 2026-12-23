"""MS-CLAP adapter smoke tests.

The real model needs a one-time weight download, so these tests only run when
POCKET_RESEARCH_MODELS=1 is set. Everything protocol-level is already covered
by the fake-adapter tests.
"""

import os

import numpy as np
import pytest

pytest.importorskip("msclap")

if os.environ.get("POCKET_RESEARCH_MODELS") != "1":
    pytest.skip(
        "set POCKET_RESEARCH_MODELS=1 to run real-model smoke tests",
        allow_module_level=True,
    )

from ranking.adapters.base import encode_with_lineage
from ranking.adapters.msclap import MsClapAdapter
from ranking.zero_shot import style_scores


@pytest.fixture(scope="module")
def adapter() -> MsClapAdapter:
    return MsClapAdapter()


def tone(freq: float, seconds: float = 2.0, sr: int = 44100) -> np.ndarray:
    t = np.linspace(0, seconds, int(sr * seconds), endpoint=False)
    return (0.4 * np.sin(2 * np.pi * freq * t)).astype(np.float32)


def test_audio_embedding_is_finite_unit_norm_1024d(adapter):
    record = encode_with_lineage(adapter, tone(220), 44100)
    assert record.dims == 1024
    assert record.revision.startswith("sha256:")
    vector = np.asarray(record.vector)
    assert np.all(np.isfinite(vector))
    assert pytest.approx(float(np.linalg.norm(vector)), abs=1e-3) == 1.0


def test_text_and_audio_live_in_comparable_space(adapter):
    texts = adapter.encode_text(["a low bass tone", "loud applause"])
    audio = adapter.encode_audio(tone(80, seconds=2.0), 44100)
    similarities = texts @ audio
    assert np.all(np.isfinite(similarities))


def test_style_scores_run_on_real_model(adapter):
    scores = style_scores(adapter, tone(440), 44100)
    assert len(scores) > 0
    assert all(np.isfinite(v) for v in scores.values())


def test_session_audio_reaches_deployed_fusion_with_real_vectors(adapter, monkeypatch):
    import io
    from unittest.mock import MagicMock

    import soundfile
    from bson import ObjectId
    from fastapi.testclient import TestClient

    from api import deps
    from api.main import app, verify_firebase_token
    from ranking.adapters import shared
    from ranking.fusion_ranker import LOGGED_SIGNAL_NAMES, SIGNAL_NAMES

    monkeypatch.setenv("POCKET_ENABLE_CLAP", "1")
    monkeypatch.setattr(shared, "_adapter", adapter)
    monkeypatch.setitem(app.dependency_overrides, verify_firebase_token, lambda: "smoke")
    db = MagicMock()
    monkeypatch.setattr(deps, "_mongo", {"pocketproducer": db})
    coll = db["fragments"]
    ids = [ObjectId(), ObjectId()]
    coll.find.return_value = [
        {"_id": oid, "representations": {"audio_semantic": {
            "vector": adapter.encode_audio(tone(hz), 44100).tolist(),
        }}}
        for oid, hz in zip(ids, [110, 440])
    ]
    audio = io.BytesIO()
    soundfile.write(audio, tone(220), 44100, format="WAV")
    client = TestClient(app)
    encoded = client.post(
        "/api/ranking/session-embed", files={"files": ("session.wav", audio.getvalue())},
    ).json()
    assert encoded["encoded"] == 1 and not encoded["timed_out"]
    session = {
        "project_id": "smoke", "bpm": 120, "key": "A minor", "track_count": 1,
        "playhead_seconds": 0, "region_audio_embeddings": encoded["embeddings"],
        "context_tags": ["bass"],
    }
    payload = {
        "session": session, "model_id": "fusion-5sig-v1",
        "candidates": [
            {"fragment_id": str(oid), "tags": [tag], "duration_seconds": 2,
             "created_at_iso": "2026-01-01T00:00:00Z", "audio_url": "synthetic.wav",
             "key": "A minor", "bpm": 120}
            for oid, tag in zip(ids, ["bass", "lead"])
        ],
    }
    ranked = client.post("/api/ranking/rank", json=payload).json()
    assert ranked["model_id"] == "fusion-5sig-v1" and not ranked["fallback_used"]
    assert len(ranked["candidates"]) == 2 and len(SIGNAL_NAMES) == 5
    assert ranked["signal_names"] == LOGGED_SIGNAL_NAMES
    for row in ranked["candidates"]:
        assert len(row["signals"]) == 7 and np.isfinite(row["signals"]).all()
        assert row["signal_available"][-2:] == [False, False]
    del session["region_audio_embeddings"]
    fallback = client.post("/api/ranking/rank", json=payload).json()
    assert fallback["model_id"] == "rules-v1" and fallback["fallback_used"]



def test_baked_audio_matches_eager_without_loading_text(tmp_path, adapter):
    from ranking.adapters.audio_graph import export_audio_graph, load_audio_graph

    path = tmp_path / "audio.pt"
    export_audio_graph(adapter, path)
    fast = load_audio_graph(path)
    assert fast.model_card == adapter.model_card
    for sr, seconds in [(16000, .25), (22050, 4), (44100, 7), (48000, 9)]:
        x = tone(261.63, seconds, sr)
        x[::100] = -.9
        x = np.column_stack([x, x * .65])
        reference = encode_with_lineage(adapter, x, sr)
        actual = encode_with_lineage(fast, x, sr)
        assert reference.input_sha256 == actual.input_sha256
        assert actual.revision == reference.revision
        np.testing.assert_allclose(actual.vector, reference.vector, atol=1e-6, rtol=1e-5)
    assert fast._model is None


def test_baked_text_matches_eager_for_roles_unicode_and_long_intents(tmp_path, adapter):
    from ranking.adapters.text_graph import export_text_graph, load_text_graph
    from ranking.role_probe import ROLE_PROMPT_TEMPLATE, ROLE_VOCAB

    path = tmp_path / "text.pt"
    export_text_graph(adapter, path)
    graph = load_text_graph(path, adapter.model_card.revision)
    for prompts in [
        [ROLE_PROMPT_TEMPLATE.format(role=role) for role in ROLE_VOCAB],
        ["a slow bass!", "柔和的钢琴 🎹", "A-minor 123 bpm", ""],
        ["rhythm " * 100],
    ]:
        np.testing.assert_allclose(graph(prompts), adapter.encode_text(prompts),
                                   atol=1e-6, rtol=1e-5)
    with pytest.raises(ValueError, match="revision"):
        load_text_graph(path, "different")
