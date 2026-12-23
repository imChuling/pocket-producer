import numpy as np
from recall_data import independent, extend


def test_all_previous_splits_excluded():
    records = [
        dict(user="a", pack="1", digest="aa"),
        dict(user="b", pack="2", digest="bb"),
    ]
    accept = independent(records)
    assert accept("c", "3", "cc")
    assert not accept("a", "3", "dd")
    assert not accept("c", "2", "ee")
    assert not accept("z", "5", "bb")


def test_repeat_does_not_change_pitch_or_speed():
    x = np.arange(123)
    np.testing.assert_array_equal(extend(x, 50), np.tile(x, 5)[:500])
