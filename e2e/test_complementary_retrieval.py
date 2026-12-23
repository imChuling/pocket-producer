"""Offline tests of the evaluation protocol, independent of trained checkpoints."""
from dataclasses import replace

import numpy as np
import pytest
from complementary_retrieval import WEIGHTS, attack_offset, compare, temporal_fit, top_k
from paired_music import as_pair

from ranking.beat_sync import HOP_LENGTH, SAMPLE_RATE, Frames
from ranking.fusion_ranker import load_weights
from ranking.grouping import pair_fusion_score


def example():
    rng = np.random.default_rng(106)
    notes = np.repeat([0, 7, 5, 2, 4, 11, 9, 0, 6, 7], 44)[:431]
    attacks = np.zeros(431)
    attacks[rng.choice(np.arange(60, 371), 34, replace=False)] = 1
    return Frames(np.eye(12)[notes].T, attacks, np.ones(431),
                  np.arange(431) * HOP_LENGTH / SAMPLE_RATE, 10.)


def later(clip, lag=43):
    return replace(clip, onset=np.pad(clip.onset[lag:], (0, lag)),
                   chroma=np.pad(clip.chroma[:, lag:], ((0, 0), (0, lag))),
                   rms=np.pad(clip.rms[lag:], (0, lag)))


def test_fractional_ties_do_not_favor_record_order():
    for i in range(16):
        assert top_k(np.ones(16), i, 1) == 1/16
        assert top_k(np.ones(16), i, 3) == 3/16
    assert top_k([1, 2, 2, 3], 1, 2) == .5
    assert top_k([1, 2, 2, 3], 3, 1) == 1
    assert top_k([1, 2, 2, 3], 0, 3) == 0


def test_unknown_delay_can_be_recovered_in_both_directions():
    a = example()
    b = later(a)
    assert attack_offset(a, b)[0] == 43
    assert attack_offset(b, a)[0] == -43
    onset, lift = temporal_fit(a, b)
    assert onset > .95 and lift > .4
    assert temporal_fit(b, a) == pytest.approx((onset, lift))
    assert temporal_fit(a, b, anchored=True)[0] < .5


def test_unavailable_alignment_is_not_a_zero_similarity():
    a = example()
    assert temporal_fit(a, None) is None
    assert temporal_fit(a, replace(a, rms=np.zeros_like(a.rms))) is None
    assert temporal_fit(a, replace(a, onset=np.zeros_like(a.onset))) is None


def test_baseline_is_existing_pair_fusion_and_invariant_to_candidate_order():
    a = example()
    source, target = as_pair([a, later(a)])
    source.update(vector=[1, 0], bpm=120, key="C")
    target.update(vector=[.8, .6], bpm=110, key="Am")
    other = {**target, "vector": [0, 1], "bpm": None}
    weights = load_weights(WEIGHTS)["weights"]
    scores, available = compare(source, [target, other], weights)
    reverse, _ = compare(source, [other, target], weights)
    assert available
    assert scores["fusion"][0] == pytest.approx(pair_fusion_score(
        weights, [1, 0], [.8, .6], 120, 110, "C", "Am", source["tags"], target["tags"],
    ))
    for name, v in scores.items():
        assert list(v) == list(reverse[name])[::-1]
    fallback, available = compare(source, [target, {**other, "representations": {}}], weights)
    assert not available
    assert np.array_equal(fallback["flexible_fusion"], [2, 1])
