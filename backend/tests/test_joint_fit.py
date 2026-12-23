from dataclasses import replace

import numpy as np
import pytest
from test_melody_fit import phrase


def test_shift_and_entrance_can_abstain_separately():
    from ranking.joint_fit import decide

    z = np.zeros((11, 12))
    assert decide(z, 0.05, 0.05) == (5, 5)
    z[:, 2] = 10
    assert decide(z, 0.05, 0.05) == (5, 2)
    z[:] = 0
    z[7, :] = 10
    assert decide(z, 0.05, 0.05) == (7, 5)
    z[1, 4] = 25
    assert decide(z, 0.05, 0.05) == (1, 4)


def test_harmony_rotation_and_uncertainty():
    from ranking import joint_fit as j
    from ranking import melody_fit as mf

    a = phrase()
    b = replace(a, chroma=np.roll(a.chroma, 4, axis=0))
    w = np.random.default_rng(5).normal(size=(mf.WIDTH, 2))
    z = j.infer(mf.context(a), w)
    assert z.shape == (43, 2, 12)
    np.testing.assert_allclose(z.sum((1, 2)), 1)
    np.testing.assert_allclose(j.infer(mf.context(b), w), np.roll(z, 4, axis=2), atol=1e-6)


def test_invalid_weights():
    from ranking.joint_fit import Joint

    with pytest.raises(ValueError):
        Joint(dict(chords=[[float("nan")] * 2] * 108))


def test_entrance_checks_direction_and_rejects_contradiction():
    from ranking.entry_fit import WIDTH, Entry
    from ranking.melody_fit import HOP

    a = phrase()
    b = replace(a, onset=np.pad(a.onset[:-20], (20, 0)))
    model = Entry(dict(weights=[1] + [0] * (WIDTH - 1), cost=0, floor=0.3))
    lag = int(round(20 * HOP))
    assert model.choose(a, b, -lag) == -lag
    assert model.choose(a, b, lag) == 0
    assert model.choose(a, a, lag) == 0


def test_combination_is_pool_relative_and_finite():
    from ranking.joint_fit import combine

    np.testing.assert_allclose(combine([(0, 2), (0, 4)], 0.5), [-0.5, 0.5])
    np.testing.assert_array_equal(combine([(1, 2)], 0.5), [0])


def test_instrument_and_three_versions_available_only_for_identified_vocal():
    from ranking import harmonic_search as hs
    from ranking import joint_fit as j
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

    joint = dict(
        chords=np.zeros((mf.WIDTH, 2)),
        weights=np.zeros(j.WIDTH),
        costs=[0.1, 0.1],
        mix=0.5,
        ranking=np.zeros(j.WIDTH),
        entry=dict(weights=np.zeros(23), cost=0.01, floor=0.25),
    )
    guard = dict(
        revision=2, key=[0] * 12, pitch=[0] * 5, timing=[0] * 14, cost=0.1, threshold=0, joint=joint
    )
    head = hs.Harmonic(
        dict(
            weights=[1] + [0] * 16,
            melody=dict(
                context=[0.01] * mf.WIDTH, pitch=[1] + [0] * 9, threshold=100, preserve=guard
            ),
        )
    )

    def run(label):
        return hs.audition(doc(label), [doc("piano"), doc("guitar")], role, head, None, True)

    assert "instrument" not in run("guitar")[0]
    rows = run("哼唱")
    assert [r["instrument"] for r in rows] == ["guitar", "piano"]
    assert all(
        r["edit"] == r["original"]["edit"] and len(r["explore"]["taste"]) == 30 for r in rows
    )
