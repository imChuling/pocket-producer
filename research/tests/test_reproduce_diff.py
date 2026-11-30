import math
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from reproduce import diff


def test_a_fresh_nan_does_not_pass_as_a_match():
    worst, notes = diff({"acc": math.nan}, {"acc": 0.93})
    assert worst == math.inf and notes


def test_nan_in_both_runs_matches():
    assert diff({"acc": math.nan}, {"acc": math.nan}) == (0.0, [])


def test_numbers_compare_by_absolute_difference():
    worst, notes = diff({"acc": [0.5, 0.25]}, {"acc": [0.5, 0.2]})
    assert math.isclose(worst, 0.05) and notes == []


def test_equal_infinities_match():
    assert diff({"x": math.inf}, {"x": math.inf}) == (0.0, [])
