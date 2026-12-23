from dataclasses import replace

import numpy as np
import pytest

from ranking.beat_sync import Frames


def phrase():
    rng = np.random.default_rng(21)
    t = np.arange(431)
    notes = rng.integers(12, size=22)[t // 20]
    return Frames(
        np.eye(12)[notes].T,
        (rng.random(len(t)) > 0.93).astype(float),
        0.08 + 0 * t,
        t * 512 / 22050,
        10,
    )


def test_stable_notes_preserve_transposition_and_ignore_rests():
    from ranking import melody_fit as mf

    a = phrase()
    a.rms[100:140] = 0
    x = mf.context(a)
    assert np.isfinite(x).all() and x.shape[1] == 12
    np.testing.assert_allclose(
        mf.context(replace(a, chroma=np.roll(a.chroma, 3, axis=0))),
        np.roll(x, 3, axis=1),
        atol=1e-6,
    )
    assert x[11, :, 0].sum() == 0
    assert x[0, :, 0].argmax() == a.chroma[:, 0].argmax()
    assert mf.context(replace(a, chroma=np.ones_like(a.chroma))) is None


def test_monotone_drift_and_no_drift():
    from ranking import melody_fit as mf

    a = phrase()
    offset, curve = mf.follow(a, a, 0, 0)
    assert abs(offset) <= 24 and max(map(abs, curve)) <= 24
    # Right performance accelerates, then falls behind.
    times = np.arange(len(a.onset))
    pos = np.interp(times, [0, 86, 172, 258, 344, 430], [0, 80, 160, 250, 342, 436])
    b = replace(
        a,
        onset=np.interp(pos, times, a.onset),
        chroma=np.stack([np.interp(pos, times, p) for p in a.chroma]),
    )
    offset, curve = mf.follow(a, b, 0, 0)
    assert max(abs(np.diff([0, *curve]))) <= 160
    assert offset + curve[1] < -110
    assert max(curve) - min(curve) > 120
    assert mf.follow(a, replace(a, onset=a.onset * 0, chroma=a.chroma * 0), 0, 320) == (
        320,
        [0] * 5,
    )


def test_invalid_predictor_rejected():
    from ranking.harmonic_search import Harmonic

    with pytest.raises(ValueError):
        Harmonic(dict(weights=[0] * 17, melody={"context": [float("nan")]}))


def test_vocal_preview_with_drift_is_opt_in_and_not_applied_to_other_sources():
    from ranking import harmonic_search as hs
    from ranking import melody_fit as mf
    from ranking.beat_sync import encode_frames
    from ranking.cross_role import role

    def doc(tag):
        return dict(
            _id=tag,
            type="audio",
            tags=[tag],
            representations=dict(
                beat_frames=encode_frames(phrase()), audio_semantic=dict(vector=[1.0, 0.0])
            ),
        )

    head = hs.Harmonic(
        dict(weights=[1] + [0] * 16, melody=dict(context=[0.01] * mf.WIDTH, pitch=[1] + [0] * 9))
    )
    for tag in ("humming", "哼唱", "vocal", "guitar"):
        row = hs.audition(doc(tag), [doc("piano")], role, head, None, True)[0]
        if tag == "guitar":
            assert len(row["taste"]) == 26 and "drift_ms" not in row["edit"]
        else:
            assert len(row["edit"]["drift_ms"]) == 5
            assert len(row["taste"]) == 30


def test_invalid_or_abrupt_warp_rejected():
    from pydantic import ValidationError

    from api.routes.fragments import FitConfirmation
    from api.routes.projects import MixSettings

    mix = dict(left="a" * 24, right="b" * 24, revision=0, loop=False, balance=50, offset_ms=0)
    for curve in ([0] * 6, [0, 0, 0, 300, 0], [0, -10, 0, 0]):
        with pytest.raises(ValidationError):
            MixSettings(**mix, drift_ms=curve)
    edit = dict(offset_ms=0, semitones=-1, drift_ms=[120, 180, 100, 100, 20])
    assert (
        FitConfirmation(partner_id="b" * 24, search="harmony", edit=edit).edit.model_dump(
            exclude_unset=True
        )
        == edit
    )


def test_weak_warp_preserves_existing_entrance():
    from ranking import melody_fit as mf

    a = phrase()
    assert mf.follow(a, a, 0, 232, threshold=100) == (232, [0] * 5)


def test_musician_may_save_fixed_playback_without_changing_server_proposal(monkeypatch):
    import asyncio

    from fastapi import HTTPException

    from api.pipeline import music_fits as mf
    from tools import project_store

    edit = dict(semitones=1, offset_ms=0, drift_ms=[40, 80, 0, -80, 0])
    monkeypatch.setattr(
        mf,
        "suggestions",
        lambda *args: dict(fits=[dict(id="b", can_pair=True, edit=edit, title="piano")]),
    )
    saved = {}

    async def create(*args, **kwargs):
        saved.update(kwargs["initial_mix"])
        return dict(already_grouped=True)

    monkeypatch.setattr(project_store, "create", create)
    with pytest.raises(HTTPException):
        asyncio.run(
            mf.confirm_pair(None, "u", "a", "b", search="harmony", edit=edit, follow_drift=False)
        )
    assert not saved["follow_drift"]
    assert saved["drift_ms"] == edit["drift_ms"]
