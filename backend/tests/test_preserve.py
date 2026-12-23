from dataclasses import replace

import numpy as np
import pytest
from test_melody_fit import phrase


def test_tonal_context_rotates_and_near_fifths_have_correct_direction():
    from ranking import preserve as p

    a = phrase()
    w = np.arange(12) * 0.2
    shifted = replace(a, chroma=np.roll(a.chroma, 3, axis=0))
    np.testing.assert_allclose(p.keys(shifted, w), np.roll(p.keys(a, w), 3))
    assert p.near(np.eye(12)[0], np.eye(12)[3])[2] == 1
    assert p.near(np.eye(12)[0], np.eye(12)[3])[5] == 0


def test_keep_original_under_ambiguity_but_fix_clear_error():
    from ranking import preserve as p

    assert p.pick(np.ones(12) / 12, 0.1) == 5
    assert p.pick(np.eye(12)[9], 0.1) == 9
    assert p.pick(np.eye(12)[5], 0.1) == 5


def test_invalid_guard_fails_closed():
    from ranking.preserve import Guard

    with pytest.raises(ValueError):
        Guard(dict(key=[0] * 12, pitch=[0] * 5, timing=[np.nan] * 10, cost=0, threshold=0))


def test_only_recomputed_versions_may_be_saved(monkeypatch):
    import asyncio

    from fastapi import HTTPException

    from api.pipeline import music_fits
    from tools import project_store

    def edit(s):
        return dict(semitones=s, offset_ms=0, drift_ms=[0] * 5)

    row = dict(
        id="b",
        title="keys",
        can_pair=True,
        edit=edit(1),
        original=dict(edit=edit(0)),
        explore=dict(edit=edit(2)),
    )
    monkeypatch.setattr(music_fits, "suggestions", lambda *args: dict(fits=[row]))
    saved = []

    async def create(*args, **kw):
        saved.append(kw["initial_mix"]["semitones"])
        return dict(already_grouped=True)

    monkeypatch.setattr(project_store, "create", create)
    for step in [0, 2, 3]:
        with pytest.raises(HTTPException):
            asyncio.run(
                music_fits.confirm_pair(None, "u", "a", "b", search="harmony", edit=edit(step))
            )
    assert saved == [0, 2]


def test_versions_match_the_previous_model_and_preserve_correct_features():
    from ranking import harmonic_search as hs
    from ranking import melody_fit as mf
    from ranking.beat_sync import encode_frames
    from ranking.cross_role import role

    def doc(tag, shift):
        a = phrase()
        clip = replace(a, chroma=np.roll(a.chroma, shift, axis=0))
        return dict(
            _id=tag,
            type="audio",
            tags=[tag],
            representations=dict(
                beat_frames=encode_frames(clip), audio_semantic=dict(vector=[1.0, 0.0])
            ),
        )

    guard = dict(revision=2, key=[0] * 12, pitch=[0] * 5, timing=[0] * 14, cost=0.1, threshold=0)

    def run(**extra):
        melody = dict(context=[0.01] * mf.WIDTH, pitch=[0] * 7 + [10, 0, 0], threshold=0.6, **extra)
        head = hs.Harmonic(dict(weights=[1] + [0] * 16, melody=melody))
        return hs.audition(doc("哼唱", 0), [doc("piano", 3)], role, head, None, True)[0]

    old = run()
    new = run(preserve=guard)
    assert new["explore"]["edit"] == old["edit"]
    assert old["edit"]["semitones"] == -3
    assert (
        new["original"]["edit"] == new["edit"] == dict(semitones=0, offset_ms=0, drift_ms=[0] * 5)
    )
    assert new["original"]["taste"] == new["taste"]
    assert new["explore"]["taste"][24] == 0.5
    assert new["taste"][24] == 0
