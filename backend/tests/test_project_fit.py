"""Project membership evidence must survive missing parts and contested ownership."""

import numpy as np


def test_set_model_sees_disagreement_and_is_permutation_invariant():
    from ranking.project_fit import pool

    x = np.array([[2, 1], [1, 2], [-3, 1]], float)
    np.testing.assert_allclose(pool(x), pool(x[::-1]))
    assert not np.allclose(pool(x), pool(x[:2]))
    assert pool(x[:1]) is None
    assert pool([[1, 1], [np.nan, 0]]) is None


def test_no_new_members_via_one_bridge_or_when_a_second_project_competes():
    from ranking.project_fit import Link, choose

    links = {"a": Link("answer", True), "b": Link("separate", False)}
    assert choose(links, {"first": ["a", "b"]}, {"first": 2.0}) is None
    links["b"] = Link("answer", True)
    assert choose(links, {"first": ["a", "b"]}, {"first": 2.0}) == "first"
    links["c"] = links["d"] = Link("layer", True)
    assert (
        choose(links, {"first": ["a", "b"], "second": ["c", "d"]}, {"first": 2.0, "second": 2.0})
        is None
    )


def test_no_membership_from_incomplete_or_negative_evidence():
    from ranking.project_fit import Link, choose

    links = {k: Link("layer", True) for k in "ab"}
    assert choose(links, {"p": ["a", "b"]}, {"p": -0.01}) is None
    assert choose(links, {"p": list("abcdef")}, {"p": 3.0}) is None
    links["c"] = Link("separate", False, conflict=True)
    assert choose(links, {"p": list("abc")}, {"p": 3.0}) is None
    assert choose(links, {"p": ["a", "a"]}, {"p": 3.0}) is None


def test_growth_reconsiders_earlier_unassigned_takes_after_a_seed():
    from ranking.project_fit import Link, evolve

    edges = {
        frozenset("ab"): Link("answer", True, seed=True),
        frozenset("ac"): Link("answer", True),
        frozenset("bc"): Link("separate", True),
    }

    def margin(candidate, project):
        return 2.0

    events = evolve("cabd", edges, margin)
    assert [(e.kind, e.members) for e in events] == [
        ("create", ("a", "b")),
        ("join", ("a", "b", "c")),
    ]
    assert events[1].trigger == "b"
    assert evolve("cabd", edges, margin, existing=[("a", "b", "c")]) == []
    assert evolve("cabd", edges, margin, existing=[("a", "d")]) == []


def test_preserve_ownership_and_quarantine_conflicting_seeds():
    from ranking.project_fit import Link, evolve

    edges = {frozenset(pair): Link("layer", True, seed=True) for pair in ("ab", "bc")}
    assert evolve("acb", edges, lambda *_: 1.0) == []
    assert evolve("abc", edges, lambda *_: 1.0, existing=[("a", "b")]) == []


def test_window_agreement_must_be_simultaneous_and_ambiguous_roles_hold():
    from tools.project_evolution import assess

    class Score:
        def margin(self, rows):
            return 1.0

    good = np.r_[2.0, 1.0, np.zeros(12)].tolist()
    bad = np.r_[-2.0, -1.0, np.zeros(12)].tolist()
    assert assess([{0: good, 8: bad}, {0: bad, 8: good}], Score()) is None
    assert assess([{0: good}, {0: good}], Score()) == 1.0
    assert assess([{0: good}, {8: good}], Score()) is None


def test_replay_cannot_turn_two_weak_pairs_into_a_seed():
    from tools.project_evolution import from_row

    row = {
        "kind": "audio",
        "roles": ["voice", "mix"],
        "mode": "answer",
        "seed": True,
        "vectors": {"0": [3, 1]},
        "duplicate": False,
    }
    assert not from_row(row).support
    assert not from_row(dict(row, roles=["voice", "voice"], duplicate=True)).seed
    assert not from_row(dict(row, kind="mixed")).support


def test_growth_compares_only_new_edges_and_rejects_other_owners():
    import pytest

    from tools.project_evolution import new_relations

    text = "The morning light was low\nWhen you came in through the door"
    a = dict(_id="a", user_id="me", type="text", raw_text=text)
    b = dict(a, _id="b")
    c = dict(a, _id="c", type="audio")
    assert new_relations(a, [a], {}, {}, None, None) == []
    with pytest.raises(ValueError):
        new_relations(a, [dict(b, user_id="other")], {}, {}, None, None)
    rows = new_relations(b, [a, c], {}, {}, None, None)
    assert len(rows) == 2 and rows[0]["shared_written_lines"] == 2
    assert rows[1]["kind"] == "mixed" and not rows[1]["seed"]
    assert all("raw_text" not in r and "b" in (r["a"], r["b"]) for r in rows)


def test_section_fit_reconsiders_two_phrases_but_leaves_playback_and_seeds_alone():
    from ranking.project_fit import WIDTH, Model, Sections
    from tools.project_evolution import plan

    def row(b, mode, sec, strength):
        v = [1.0, -0.2, strength] + [0.0] * (WIDTH - 3)
        return dict(
            a="x",
            b=b,
            roles=["voice", "bed"],
            kind="audio",
            vectors={sec: v},
            mode=mode,
            seed=False,
            duplicate=False,
        )

    model = Model(np.zeros(4 * WIDTH + 1), 5.0)
    trial = Model(model.coefficients, model.threshold, Sections(np.eye(WIDTH)[2], 2, 4))
    a = row("a", "answer", 0, 2.2)
    b = row("b", "layer", 8, 2.4)
    rows = [a, b]
    assert not plan("x", rows, model, ["ab"])
    assert not plan("abx", rows, trial)
    assert plan("x", rows, trial, ["ab"])[0].members == ("a", "b", "x")
    assert not plan("x", [a, dict(b, mode="separate")], trial, ["ab"])
    assert not plan("x", [a, dict(b, duplicate=True)], trial, ["ab"])
    assert not plan("x", [a, dict(b, roles=["mix", "voice"])], trial, ["ab"])
    assert not plan("x", [a, dict(b, vectors={})], trial, ["ab"])
    assert not plan("x", [a, b, dict(a, b="c"), dict(b, b="d")], trial, ["ab", "cd"])
    assert a["mode"] == "answer" and b["mode"] == "layer" and set(b["vectors"]) == {8}


def test_unaligned_scoring_cannot_cherry_pick_a_window_or_a_single_member():
    from ranking.project_fit import WIDTH, Sections

    model = Sections(np.eye(WIDTH)[0], 2, 4)

    def clip(x):
        return [x] + [0] * (WIDTH - 1)

    assert model.score({0: clip(10), 8: clip(-8)}) == 1
    assert model.score({0: clip(np.nan)}) is None
    assert model.score({}) is None
    assert model.margin([9, 1, 1]) < 0
    assert model.margin([5, 5, 4]) > 0
    assert model.margin([5, None]) is None


def test_high_scores_without_a_supported_arrangement_do_not_move_a_take():
    from ranking.project_fit import WIDTH, Link, Sections

    scorer = Sections(np.eye(WIDTH)[0], 2, 4)
    strong = Link("separate", True, section=6)
    assert scorer.review([strong, strong]) is None
    assert scorer.review([strong, strong, Link("answer", True, section=1)]) is None
    assert scorer.review([strong, Link("layer", True, section=6)]) > 0
    assert scorer.review([strong, Link("layer", True, section=6, conflict=True)]) is None
