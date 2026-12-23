import numpy as np
import pytest

from sketch_listen import ballot, render_mix


def test_both_neither_and_unsure_are_separate():
    key = [dict(id="a", new="B", offered=False), dict(id="b", new="A", offered=True)]
    assert ballot(key, {"a": "B", "b": "neither"}) == {"preferred_new": 1, "neither": 1}
    assert ballot(key, {"a": "both", "b": "unsure"}) == {"both": 1, "unsure": 1}
    assert ballot(key, {}) == {}
    with pytest.raises(ValueError):
        ballot(key, {"c": "A"})
    with pytest.raises(ValueError):
        ballot(key, {"a": "x"})


def test_mixing_is_equal_duration_unclipped_and_has_fades():
    a = np.sin(np.arange(200000))
    mix = render_mix(a, a, 150000)
    assert mix.shape == (150000,)
    assert mix[0] == mix[-1] == 0 and 0.01 < np.max(abs(mix)) <= 0.99
