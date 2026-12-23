import numpy as np
import pytest

from ranking.beat_sync import Frames
from ranking.part_match import DIM, Network, describe, features


def clip(seed=3, transpose=0):
    rng = np.random.default_rng(seed)
    return Frames(
        np.roll(rng.random((12, 431)), transpose, axis=0),
        rng.random(431),
        np.ones(431),
        np.arange(431) * 512 / 22050,
        10.0,
    )


def test_pitch_equivariance_and_missing_audio():
    x = features(describe(clip()), describe(clip(4)))
    y = features(describe(clip(3, 5)), describe(clip(4, 5)))
    assert x.shape == (DIM,) and np.isfinite(x).all()
    np.testing.assert_allclose(x, y, atol=1e-5)
    assert describe(None) is None
    assert not np.allclose(x, features(describe(clip()), describe(clip(4, 1))))


def test_reject_bad_checkpoint():
    with pytest.raises(ValueError):
        Network({"version": "part-match-v1", "params": {"w": [float("nan")]}})


def test_rerank_tracks_actual_scores_and_defaults_to_previous():
    from ranking.cross_role import shortlist_rows

    rows = [dict(id=str(i), signals=[i] * 3, role=None, learned=-i) for i in range(5)]
    assert shortlist_rows(rows, None, 0)[0]["id"] == "4"
    assert shortlist_rows(rows, None, 1)[0]["id"] == "0"
    rows[2].pop("learned")
    assert shortlist_rows(rows, None, 1)[0]["id"] == "4"
