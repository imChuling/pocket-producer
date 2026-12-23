import numpy as np
import pytest

from ranking import music_context as mc
from ranking.beat_sync import Frames


def clip(seed):
    rng = np.random.default_rng(seed)
    i = np.arange(431)
    pitches = np.eye(12)[rng.integers(12, size=22)[i // 20]].T
    attacks = (i % 20 == 0).astype(float)
    return Frames(pitches, attacks, (i % 120 < 92) * (0.05 + attacks), i * 512 / 22050, 10.0)


def test_order_and_symmetry():
    a, b = clip(2), clip(5)
    x = mc.temporal(a, b)
    assert np.isfinite(x).all()
    np.testing.assert_allclose(x, mc.temporal(b, a), atol=1e-6)
    assert mc.temporal(a, a)[0] > x[0]
    a.chroma[:] = 0
    a.rms[:] = 0
    assert np.isfinite(mc.temporal(a, b)).all()


def test_pulse_views_and_bad_weights():
    x = mc.views(clip(1))
    assert x.shape == (96, mc.CHANNELS)
    assert np.isfinite(x).all()
    with pytest.raises(ValueError):
        mc.Meter(dict(w=[float("nan")]))


def test_agreement_and_conservative_limit():
    from ranking.library_match import Library

    knots = np.tile(np.linspace(-1, 1, 256), (3, 1))
    guard = mc.Agreement(dict(knots=knots))
    assert guard.score(0.5, 1.0) == pytest.approx(0.75)
    with pytest.raises(ValueError):
        mc.Agreement(dict(knots=-knots))
    with pytest.raises(ValueError):
        Library(dict(cuts=[1] * 5, gate=[0] * 12, sequence=[0] * 7, reference_cuts=[1] * 5))


def test_drift_is_symmetric_and_ignores_steady_energy():
    a, b = mc.accents(clip(1)), mc.accents(clip(2))
    b = np.roll(b, 3, axis=1)
    np.testing.assert_allclose(mc.drift(a, b), mc.drift(b, a), atol=1e-8)
    np.testing.assert_allclose(mc.drift(a, np.ones_like(b)), 0)
