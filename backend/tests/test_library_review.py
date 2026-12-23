"""Regression cases use synthetic fragment IDs and recordings only."""

import numpy as np


def test_link_repair_is_private_repeatable_and_excludes_mirrors():
    from tools.library_review import reconcile

    fragments = [
        dict(_id="f", user_id="a", project_id="p"),
        dict(_id="g", user_id="a"),
        dict(_id="x", user_id="b"),
    ]
    projects = [
        dict(_id="p", user_id="a", fragment_ids=["f", "f", "x"]),
        dict(
            _id="q",
            user_id="a",
            fragment_ids=["f", "g"],
            next_action="old",
            mix={"left": "f", "right": "g"},
        ),
        dict(_id="m", user_id="a", fragment_ids=["g"], audiotool_project_id="s"),
    ]
    fs, ps = reconcile(fragments, projects)
    assert projects[1]["next_action"] == "old" and "project_id" not in fragments[1]
    assert [p["fragment_ids"] for p in ps] == [["f"], ["g"], ["g"]]
    assert ps[2] == projects[2] and "next_action" not in ps[1] and "mix" not in ps[1]
    assert fs[1]["project_id"] == "q" and "project_id" not in fs[2]
    assert reconcile(fs, ps) == (fs, ps)


def test_two_forward_links_are_not_permission_to_guess():
    from tools.library_review import reconcile

    fs, ps = reconcile(
        [dict(_id="a", user_id="u")], [dict(_id=p, user_id="u", fragment_ids=["a"]) for p in "pq"]
    )
    assert "project_id" not in fs[0] and not any(p["fragment_ids"] for p in ps)


def test_unsteady_pulse_is_not_a_global_tempo_or_a_key():
    from agents.compact import _summary
    from agents.memory import _compute_pairwise_signals
    from tools.library_review import section_evidence

    envelope = np.zeros(4800)
    envelope[::25] = 1
    assert section_evidence(envelope, 50, 120)["section_support"] == 1
    envelope[:1800] = 0
    support = section_evidence(envelope, 50, 120)["section_support"]
    assert 0.5 <= support < 0.8
    f = dict(
        type="audio",
        bpm=120,
        key="G",
        audio_features=dict(
            bpm=120, estimated_key=None, rhythm=dict(confidence="medium", section_support=support)
        ),
    )
    assert _compute_pairwise_signals(f, f)["tempo_match"] is None
    assert not _summary(f).get("key") and not _summary(f).get("bpm")
    assert not _summary(f)["audio_features"].get("bpm")
    f["audio_features"]["rhythm"] = dict(confidence="low")
    assert not _summary(f).get("bpm")
    f["user_edited_fields"] = ["bpm", "key"]
    assert _summary(f)["bpm"] == 120 and _summary(f)["key"] == "G"


def test_two_distinct_written_lines_not_repeated_hook_or_transcript():
    from agents.memory import _compute_pairwise_signals as signals

    a = dict(type="text", raw_text="On a quiet morning breeze\nOn a quiet morning breeze")
    assert not signals(a, a).get("shared_written_lines")
    b = dict(a, raw_text="ON A QUIET MORNING BREEZE!\n城市的风吹过安静的街道")
    assert signals(b, dict(b, text="unrelated"))["shared_written_lines"] == 2
    assert not signals(b, dict(b, type="audio")).get("shared_written_lines")


def test_unsupported_edit_is_replaced_without_touching_the_draft():
    from tools.library_review import grounded_action

    f = dict(
        type="audio",
        bpm=132,
        audio_features=dict(rhythm=dict(confidence="low"), estimated_key=None),
    )
    for action in ("Time-stretch to 132 BPM", "Transpose by 2 semitones", "量化到网格"):
        proposal = {"action": action}
        replacement = grounded_action(proposal, [f])
        assert replacement["action"] != action and proposal["action"] == action
    safe = {"action": "Try the second verse after the intro"}
    assert grounded_action(safe, [f]) == safe
    edited = dict(f, user_edited_fields=["bpm"])
    tempo = {"action": "Compare at 132 BPM"}
    assert grounded_action(tempo, [edited]) == tempo


def test_extended_intro_cannot_be_outvoted_by_a_long_steady_ending():
    from tools.library_review import section_evidence

    envelope = np.zeros(14400)
    envelope[1800::25] = 1
    data = section_evidence(envelope, 50, 120)
    assert data["section_support"] > 0.8
    assert data["unsupported_run"] == 3
    assert data["confidence"] == "low"


def test_role_consistency_and_multisection_audition_gate():
    from tools.library_review import audition_candidate, section_role

    assert section_role(["voice", "music", "backing", "music"]) == "mix"
    assert section_role(["backing", "voice"]) == "uncertain"
    assert section_role(["voice", "voice", "noise"]) == "voice"
    assert not audition_candidate("voice", "mix", [2, 1])
    assert not audition_candidate("voice", "instrument", [3, -1])
    assert audition_candidate("instrument", "voice", [1, -1, 2])


def test_no_invented_tempo_for_ambiguous_legacy_audio():
    from tools.library_review import musical_input

    f = dict(type="audio", bpm=120, audio_features={"rhythm": {"confidence": "ambiguous"}})
    assert musical_input(f).get("bpm") is None and f["bpm"] == 120
