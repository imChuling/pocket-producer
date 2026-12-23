import numpy as np
import pytest

from ranking import beat_sync
from ranking import sketch_match as sm


def sample(step=22, key=0, phase=0):
    notes = (np.array([0, 4, 7, 5, 7, 2, 0, 4]) + key) % 12
    beats = np.arange(431)
    return beat_sync.Frames(
        np.eye(12)[notes[beats // 22 % 8]].T,
        ((beats - phase) % step == 0).astype(float),
        np.ones(431),
        beats * 512 / 22050,
        10.0,
    )


def test_symmetry_transposition_and_different_starts():
    a, b = sm.extract(sample()), sm.extract(sample(22, 4, 11))
    x = sm.compare(a, b)
    np.testing.assert_allclose(x, sm.compare(b, a), atol=1e-6)
    np.testing.assert_allclose(
        x, sm.compare(sm.extract(sample(key=4)), sm.extract(sample(22, 8, 11))), atol=1e-6
    )
    assert x[0] > sm.compare(a, sm.extract(sample(27)))[0]
    assert sm.extract(None) is None
    assert sm.extract(sample(999, phase=900)) is None


def checkpoint():
    return dict(
        version="sketch-v1",
        pulse=[0.0] * (sm.PULSE + 1),
        tonal=[0.0] * (sm.TONAL + 1),
        threshold=0.4,
        pitched_threshold=0.4,
    )


def test_percussion_ignores_pitch_and_invalid_weights_rejected():
    m = sm.Model(checkpoint())
    x = sm.compare(sm.extract(sample()), sm.extract(sample()))
    assert m.score(x, False) < m.threshold < m.score(x, True)
    for k, v in [
        ("threshold", 0),
        ("threshold", float("nan")),
        ("pulse", [0]),
        ("version", "other"),
    ]:
        with pytest.raises(ValueError):
            sm.Model({**checkpoint(), k: v})


def test_same_role_backing_can_match_another_instrument_and_decline():
    from ranking.cross_role import find_fits

    def doc(idx, tag):
        return dict(
            _id=str(idx),
            tags=[tag],
            user_edited_fields=["tags"],
            representations={
                "beat_frames": beat_sync.encode_frames(sample()),
                "audio_semantic": {"vector": [1, 0]},
            },
        )

    a, b, c, d = [doc(i, x) for i, x in enumerate(["piano", "guitar", "drums", "vocals"])]

    def select(candidates, threshold=0.4):
        return find_fits(
            a,
            candidates,
            [1, 1, 0, 0, 0],
            sketch=sm.Model(
                {**checkpoint(), "threshold": threshold, "pitched_threshold": threshold}
            ),
        )

    assert not select([b, d])
    assert [r["id"] for r in select([b, c, d])] == ["2"]
    assert {r["id"] for r in select([b, c, d], 0.1)} == {"1", "2", "3"}
    assert not select([c], 0.6)
    assert not select([a], 0.1)
    assert not select([doc(7, "piano")], 0.1)


def test_different_cutoffs_and_pool_size_penalty():
    m = sm.Model({**checkpoint(), "pitched_threshold": 0.2})
    np.testing.assert_allclose(m.strength(np.array([0.2, 0.4]), np.array([False, True]), 8), [1, 1])
    assert m.strength(0.41, True, 32) < 1
    assert m.strength(0.41, True, 1) > 1


def test_requested_gate_never_silently_falls_back(monkeypatch, tmp_path):
    import asyncio
    from unittest.mock import MagicMock

    from fastapi import HTTPException

    from api.pipeline.music_fits import confirm_pair, suggestions

    db = MagicMock()
    monkeypatch.setenv("POCKET_SKETCH_WEIGHTS", str(tmp_path / "missing.json"))
    assert suggestions(db, "u", "a", search="across") == {
        "fits": [],
        "reason": "sketch_unavailable",
        "search": "across",
    }
    with pytest.raises(HTTPException) as exc:
        asyncio.run(confirm_pair(db, "u", "a", "b", search="across"))
    assert exc.value.status_code == 409


def test_a_mixed_or_negated_drum_tag_never_exempts_pitch():
    for tags in [["no drums"], ["guitar", "drums"], ["lead vocals", "drums"], ["无鼓组"]]:
        assert sm.instrument({"tags": tags, "user_edited_fields": ["tags"]}) != "drums"
    assert sm.instrument({"tags": ["drum kit"]}) == "drums"
    assert sm.instrument({"tags": ["木吉他"]}) == "guitar"


def test_trained_drum_routing_is_local_and_user_edits_win():
    weights = [1.0] + [0.0] * 1023
    model = sm.Model({**checkpoint(), "drum_axis": weights, "drum_cutoff": 0.7})
    doc = dict(
        tags=["melody"], role_hint="melody", representations={"audio_semantic": {"vector": weights}}
    )
    assert model.route(doc)["role_hint"] == "percussion"
    assert doc["role_hint"] == "melody"
    doc.update(tags=["guitar"], user_edited_fields=["tags"])
    assert model.route(doc) is doc
    with pytest.raises(ValueError):
        sm.Model({**checkpoint(), "drum_axis": [1.0], "drum_cutoff": 0.7})


def test_drum_probe_cannot_discard_a_detected_vocal_pitch():
    weights = [1.0] + [0.0] * 1023
    model = sm.Model({**checkpoint(), "drum_axis": weights, "drum_cutoff": 0.7})
    doc = dict(
        tags=["vocal"], role_hint="vocal", representations={"audio_semantic": {"vector": weights}}
    )
    assert model.route(doc) is doc
