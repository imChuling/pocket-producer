import numpy as np
import pytest

from ranking import pulse_match as pm
from ranking.beat_sync import Frames


def take(period, phase):
    i = np.arange(431)
    x = (i % period == phase).astype(float)
    return Frames(np.ones((12, len(i))), x, 0.03 + x, i * 512 / 22050, 10)


def test_matching_accent_periods_ignore_start():
    a, b, c = [pm.profile(t) for t in [take(22, 0), take(22, 9), take(28, 0)]]
    x = pm.compare(a, b)
    assert x[0] > pm.compare(a, c)[0]
    np.testing.assert_allclose(x, pm.compare(b, a), atol=1e-6)
    assert np.isfinite(x).all()


def test_bad_model_never_replaces_base():
    from ranking.sketch_match import Model

    with pytest.raises(ValueError):
        Model(
            dict(
                version="sketch-v1",
                pulse=[0.0] * 13,
                tonal=[0.0] * 11,
                threshold=0.5,
                pitched_threshold=0.5,
                pulse_net={"hidden": [float("nan")]},
            )
        )


def test_period_evidence_can_peak_at_multiple_rates():
    a = pm.clock(take(22, 0))
    assert a.shape == (96, pm.CHANNELS)
    assert np.isfinite(a).all()
    peak = np.argmax(a[:, 0])
    assert min(peak, 96 - peak) < 8
    assert pm.agreement(np.eye(96)[0], np.eye(96)[95]) > pm.agreement(np.eye(96)[0], np.eye(96)[80])


def test_personal_descriptors_are_symmetric_bounded_and_include_instrument():
    from ranking.beat_sync import encode_frames
    from ranking.cross_role import find_fits

    def part(i, tag, phase):
        return dict(
            _id=i,
            type="audio",
            tags=[tag],
            user_edited_fields=["tags"],
            representations={
                "audio_semantic": {"vector": [1, 0]},
                "beat_frames": encode_frames(take(22, phase)),
            },
        )

    x, y = part("a", "vocal", 0), part("b", "guitar", 4)

    def result(a, b):
        return find_fits(a, [b], [1, 1, 0, 0, 0], personal=True)[0]["taste"]

    out = result(x, y)
    assert len(out) == 14 and np.max(np.abs(out)) <= 1
    np.testing.assert_allclose(out, result(y, x), atol=0.001)
    assert out[-4:] == [1, 1, 0, 0]
    assert "taste" not in find_fits(x, [y], [1, 1, 0, 0, 0])[0]


def test_pool_penalty_monotonic_and_unchanged_below_eight():
    from ranking.sketch_match import Model

    data = dict(
        version="sketch-v1",
        pulse=[0.0] * 13,
        tonal=[0.0] * 11,
        threshold=0.5,
        pitched_threshold=0.5,
        penalties=[1, 1.2, 1.4, 1.5, 1.7],
    )
    model = Model(data)
    assert model.strength(0.5, True, 1) == model.strength(0.5, True, 8) == 1.0
    assert model.strength(0.5, True, 32) == pytest.approx(1 / 1.4)
    with pytest.raises(ValueError):
        Model({**data, "penalties": [1, 1, 0.7, 1, 1]})


def test_production_policy_keeps_single_and_large_searches_on_baseline():
    from ranking.sketch_match import Model

    prior = dict(
        version="sketch-v1",
        pulse=[0.0] * 13,
        tonal=[0.0] * 11,
        threshold=0.6,
        pitched_threshold=0.5,
    )
    m = Model(dict(prior, threshold=0.4, prior=prior))
    assert m.for_pool(1).threshold == 0.6
    assert m.for_pool(2).threshold == 0.4
    assert m.for_pool(8).threshold == 0.4
    assert m.for_pool(9).threshold == 0.6
    assert m.for_pool(100).threshold == 0.6
    with pytest.raises(ValueError):
        Model(dict(prior, prior=dict(prior, prior=prior)))
