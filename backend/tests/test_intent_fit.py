from dataclasses import replace

import numpy as np
import pytest
from test_melody_fit import phrase


def test_persistent_delay_and_pitch_rotation():
    from ranking.intent_fit import TICKS, evidence

    a = phrase()
    b = replace(
        a,
        chroma=np.roll(np.pad(a.chroma[:, :-23], ((0, 0), (23, 0))), 3, axis=0),
        onset=np.pad(a.onset[:-23], (23, 0)),
    )
    features = evidence(a, b, -3)
    assert TICKS[features[:, 0].argmax()] == -23
    assert TICKS[features[:, 1].argmax()] == -23
    np.testing.assert_allclose(
        features, evidence(a, replace(b, chroma=np.roll(b.chroma, -3, axis=0)), 0), atol=1e-5
    )


def test_ambiguous_periodic_or_missing_evidence_cannot_drive_edits():
    from ranking.intent_fit import TICKS, decide

    assert decide(np.zeros(101), 0.2) == ("abstain", 0)
    z = np.zeros(101)
    z[abs(TICKS) == 24] = 20
    assert decide(z, 0.2) == ("abstain", 0)
    z[TICKS == 24] = 0
    assert decide(z, 0.2) == ("adjust", -557)
    z[TICKS == 0] = 23
    assert decide(z, 0.2) == ("keep", 0)


def test_tonic_prior_transposes_and_preserves_uncertainty():
    from ranking.harmonic_search import profile
    from ranking.intent_fit import key_features

    a = phrase()
    b = replace(a, chroma=np.roll(a.chroma, 2, axis=0))
    x, y = [key_features(profile(c)) for c in (a, b)]
    assert x.shape[0] == 24
    np.testing.assert_allclose(
        np.roll(x.reshape(2, 12, -1), 2, axis=1), y.reshape(2, 12, -1), atol=1e-6
    )


def test_reject_corrupt_checkpoint():
    from ranking.intent_fit import Intent

    with pytest.raises(ValueError):
        Intent({"time": [np.nan]})


def test_tonic_is_finite_even_for_concentrated_distributions():
    from ranking.harmonic_search import profile
    from ranking.intent_fit import KEY_WIDTH, tonic

    mass = tonic(profile(phrase()), np.arange(KEY_WIDTH) * 80, np.zeros(12), 0.5)
    assert np.isfinite(mass).all()
    np.testing.assert_allclose(mass.sum(), 1)
