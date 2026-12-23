from dataclasses import replace

import numpy as np
import pytest

from ranking import library_match as lib
from ranking.beat_sync import Frames


def clip():
    rng = np.random.default_rng(20)
    t = np.arange(420)
    x = np.eye(12)[rng.integers(12, size=21)[t // 20]]
    return Frames(
        x.T, (t % 20 == 0).astype(float), np.full(len(t), 0.1), t * 512 / 22050, 420 * 512 / 22050
    )


def test_recover_known_pitch_and_late_entry_with_no_wrap():
    from ranking import harmonic_search as hs

    a = clip()
    b = replace(a, chroma=np.pad(np.roll(a.chroma[:, :-30], 3, axis=0), ((0, 0), (30, 0))))
    g = hs.grid(hs.profile(a), hs.profile(b))
    assert np.isfinite(g).all()
    i, j = np.unravel_index(g[:, :, 0].argmax(), g.shape[:2])
    assert (hs.LAGS[i], hs.SHIFTS[j]) == (-3, -3)
    assert g[i, j, 0] > 0.99
    assert hs.profile(replace(a, rms=a.rms * 0)) is None
    assert hs.profile(replace(a, chroma=np.ones_like(a.chroma))) is None


def test_invalid_harmonic_parameters_fail_closed():
    with pytest.raises(ValueError):
        lib.Library(
            dict(
                cuts=[1] * 5, gate=[0] * 12, sequence=[0] * 7, harmonic=dict(weights=[float("nan")])
            )
        )


def test_global_transposition_invariance_and_progression_order():
    from ranking import harmonic_search as hs

    a = clip()

    def view(x):
        return hs.profile(replace(a, chroma=x))

    base = view(a.chroma)
    shifted = view(np.roll(a.chroma, 4, axis=0))
    seq = hs.grid(base, base)
    np.testing.assert_allclose(seq, hs.grid(shifted, shifted), atol=1e-6)
    i, j = hs.ZERO
    assert seq[i, j, 1] > hs.grid(base, view(a.chroma[:, ::-1]))[i, j, 1]


def test_harmonic_audition_does_not_treat_drums_or_missing_evidence_as_pitch():
    from ranking import harmonic_search as hs
    from ranking.beat_sync import encode_frames
    from ranking.cross_role import role

    def doc(name):
        return dict(
            _id=name,
            type="audio",
            tags=[name],
            representations=dict(
                beat_frames=encode_frames(clip()), audio_semantic=dict(vector=[1.0, 0.0])
            ),
        )

    head = hs.Harmonic(dict(weights=[5] + [0] * 16))
    query = doc("vocal")
    peers = [doc("piano"), doc("drums"), doc("vocals"), dict(_id="empty")]
    results = hs.audition(query, peers, role, head, None, True)
    assert [r["id"] for r in results] == ["piano"]
    assert results[0]["edit"] == dict(semitones=0, offset_ms=0)
    assert len(results[0]["taste"]) == 26
    assert not hs.audition(doc("drums"), peers, role, head, None, False)
    assert not hs.audition(query, peers, role, head, lambda _: [], False)
    assert head.choose(np.zeros((11, 12, 17))) is None


def test_confirm_only_same_harmonic_edit(monkeypatch):
    import asyncio

    from fastapi import HTTPException

    from api.pipeline import music_fits as mf

    def mock(*args):
        return {"fits": [dict(id="b", can_pair=True, edit=dict(semitones=-3, offset_ms=232))]}

    monkeypatch.setattr(mf, "suggestions", mock)
    with pytest.raises(HTTPException) as exc:
        asyncio.run(
            mf.confirm_pair(
                None, "u", "a", "b", search="harmony", edit=dict(semitones=1, offset_ms=232)
            )
        )
    assert exc.value.status_code == 409


def test_alignment_features_follow_attacks_with_both_signs():
    from ranking import harmonic_search as hs

    a = clip()
    a.onset[:] = np.random.default_rng(201).random(len(a.onset))
    for lag in (-20, 30):
        b = replace(a, onset=np.roll(a.onset, lag))
        x = hs.entrances(a, b)
        assert hs.LAGS[x[:, 0].argmax()] == -lag // 10
        assert np.isfinite(x).all()
    with pytest.raises(ValueError):
        hs.Harmonic(dict(weights=[0] * hs.N, placement=[1]))
