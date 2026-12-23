"""Checks for the bounded two-agent path for new, unassigned recordings."""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from bson import ObjectId

from api.pipeline import fusion_grouping as fg


@pytest.fixture
def case(monkeypatch):
    from agents import compact, memory, producer

    source, neighbour = str(ObjectId()), str(ObjectId())
    clip = {"_id": source, "user_id": "u", "status": "ready", "title": "Rain",
            "type": "audio", "tags": ["synth"], "audio_features": {"bpm": 120}}
    other = {**clip, "_id": neighbour, "title": "Thunder", "score": .8,
             "computed_signals": {"fusion_pair_score": 17.4}}
    db = MagicMock()
    db["fragments"].find_one.return_value = clip
    db["fragments"].find.return_value = [clip, other]
    async def lookup(_, limit, mcp_url):
        assert limit == 6 and mcp_url is None
        return json.dumps({"neighbors": [other], "threshold_applied": .55})
    monkeypatch.setattr(memory, "search_neighbours", lookup)
    monkeypatch.setattr(producer, "create_project_from_fragments", AsyncMock(
        return_value=json.dumps({"project_id": str(ObjectId())})))
    calls = []
    proposed = {"decision": "new_project", "members": [0], "title": "Storm",
                "narrative": "These ideas share a rainy mood.",
                "action": "Try the bass under the synth", "minutes": 10}
    relations = [{"index": 0, "relationship": "same_song_candidate", "evidence": "Rain"}]

    async def ask(agent, uid, message):
        calls.append((agent.name, uid, message))
        data = {"analysis": relations} if agent.name == "memory" else proposed
        return agent.output_schema.model_validate(data)

    original_ask = compact._ask
    monkeypatch.setattr(compact, "_ask", ask)
    monkeypatch.delenv("POCKET_EDIT_CONTEXT", raising=False)
    token = fg.HYBRID.set(fg.HybridContext(None))

    def run():
        return asyncio.run(compact.group_new_recording(db, "u", source, clip, "balanced"))

    try:
        yield SimpleNamespace(
            **locals(), real_ask=original_ask, create=producer.create_project_from_fragments,
        )
    finally:
        fg.HYBRID.reset(token)


def test_memory_then_producer_with_bounded_evidence(case):
    from agents import compact
    case.clip["representations"] = {"audio_semantic": {"vector": [.3] * 1024}}
    result = case.run()
    assert result["decision"] == "new_project"
    assert result["next_action"]["estimated_time"] == "10 min"
    assert [(name, user) for name, user, _ in case.calls] == [("memory", "u"), ("producer", "u")]
    for _, _, data in case.calls:
        assert "17.4" in data and "representations" not in data
    assert "same_song_candidate" in case.calls[1][2]
    assert case.create.await_args.kwargs["fragment_ids"] == [case.source, case.neighbour]
    assert compact._agents()[0].tools == [] and compact._agents()[1].tools == []


@pytest.mark.parametrize("members", [[1], [-1], [0, 0], []])
def test_cannot_create_projects_with_invented_members(case, members):
    case.proposed["members"] = members
    assert case.run() == {}
    case.create.assert_not_awaited()


def test_fusion_does_not_override_no_group(case):
    case.proposed.update(decision="no_group", members=[])
    assert case.run()["decision"] == "no_group"
    case.create.assert_not_awaited()


@pytest.mark.parametrize("field", ["notes", "comments", "project_id"])
def test_complex_groups_stay_with_original_agents(case, field):
    case.other[field] = "needs full context"
    assert case.run() is None
    assert not case.calls


def test_unrelated_candidate_cannot_be_forced_into_project(case):
    case.relations[0]["relationship"] = "unrelated"
    assert case.run() == {}
    case.create.assert_not_awaited()


def test_changed_source_is_not_grouped_from_stale_analysis(case):
    case.db["fragments"].find.return_value = [{**case.clip, "notes": "keep separate"}, case.other]
    assert case.run() == {}
    case.create.assert_not_awaited()


def test_adk_runs_two_structured_turns_without_tool_loops(monkeypatch):
    from google.adk.models.google_llm import Gemini
    from google.adk.models.llm_response import LlmResponse
    from google.genai import types

    from agents import compact

    responses = [
        {"analysis": [{"index": 0, "relationship": "unrelated", "evidence": "Different themes"}]},
        {"decision": "no_group", "members": [], "title": "", "narrative": "Keep these separate.",
         "action": "", "minutes": 0},
    ]
    requests = []

    async def model(self, llm_request, stream=False):
        requests.append(llm_request)
        yield LlmResponse(content=types.Content(
            role="model", parts=[types.Part(text=json.dumps(responses[len(requests) - 1]))],
        ))

    monkeypatch.setattr(Gemini, "generate_content_async", model)
    for i, agent in enumerate(compact._agents()):
        output = asyncio.run(compact._ask(agent, "synthetic", "Evidence"))
        assert output.model_dump() == responses[i]
    assert len(requests) == 2
    # Verify the wire config after ADK applies the schema and model defaults.
    assert [r.config.max_output_tokens for r in requests] == [1536, 2048]
    assert all(not req.config.tools for req in requests)
    assert all(req.config.response_schema or req.config.response_json_schema for req in requests)


def test_foreign_neighbour_is_never_sent_to_either_model(case):
    case.other["user_id"] = "other"
    assert case.run() is None
    assert not case.calls
    case.create.assert_not_awaited()


def test_first_recording_without_another_ready_candidate_uses_no_gemini_turns(monkeypatch):
    import agents
    from api.pipeline import grouping

    monkeypatch.setenv("POCKET_COMPACT_GROUPING", "1")
    monkeypatch.setenv("POCKET_GROUPING_MODE", "hybrid")
    monkeypatch.setattr(agents, "group_fragment_with_agents", AsyncMock(return_value=None))
    monkeypatch.setattr(fg, "prepare_hybrid", AsyncMock(return_value=None))
    db = MagicMock()
    db["fragments"].find_one.return_value = None
    oid = ObjectId()
    asyncio.run(grouping._group_after_detach(db, "u", str(oid), 0, None, automatic=True))
    agents.group_fragment_with_agents.assert_not_awaited()
    fg.prepare_hybrid.assert_not_awaited()
    assert db["fragments"].find_one.call_args.args[0] == {
        "user_id": "u", "_id": {"$ne": oid}, "status": "ready",
    }


@pytest.mark.parametrize("visible", [True, False])
def test_recent_peer_not_yet_indexed(case, monkeypatch, visible):
    from agents import memory

    empty = json.dumps({"neighbors": [], "threshold_applied": .55})
    matches = json.dumps({"neighbors": [case.other], "threshold_applied": .55})
    lookup = AsyncMock(side_effect=[empty, empty, matches if visible else empty, empty])
    monkeypatch.setattr(memory, "search_neighbours", lookup)
    pause = AsyncMock()
    monkeypatch.setattr(asyncio, "sleep", pause)
    result = case.run()
    assert lookup.await_count == (3 if visible else 4)
    assert sum(c.args[0] for c in pause.await_args_list) <= 5
    if visible:
        assert result["decision"] == "new_project"
        assert [agent for agent, *_ in case.calls] == ["memory", "producer"]
        case.create.assert_awaited_once()
    else:
        assert result == {}
        assert not case.calls
        case.create.assert_not_awaited()

def test_equal_scores_give_the_same_evidence_in_either_order(case, monkeypatch):
    from agents import memory

    other = {**case.other, "_id": str(ObjectId()), "title": "Wind"}
    pairs = [case.other, other]
    case.relations.append({"index": 1, "relationship": "unrelated", "evidence": "Wind"})
    case.proposed.update(decision="no_group", members=[])

    async def tied(*args, **kwargs):
        return json.dumps({"neighbors": pairs, "threshold_applied": .55})

    monkeypatch.setattr(memory, "search_neighbours", tied)
    assert case.run()["decision"] == "no_group"
    pairs.reverse()
    assert case.run()["decision"] == "no_group"
    assert case.calls[:2] == case.calls[2:]

@pytest.mark.parametrize("raced", [True, False])
def test_project_membership_commits_in_one_session(monkeypatch, raced):
    from agents import producer

    db = MagicMock()
    session = db.client.start_session.return_value.__enter__.return_value
    session.with_transaction.side_effect = lambda callback: callback(session)
    fragments, projects = MagicMock(), MagicMock()
    db.__getitem__.side_effect = {"fragments": fragments, "projects": projects}.__getitem__
    fragments.count_documents.return_value = 2
    ids = [str(ObjectId()), str(ObjectId())]
    existing = str(ObjectId())
    fragments.find.return_value = [{"project_id": existing}] if raced else []
    projects.insert_one.return_value.inserted_id = ObjectId()
    fragments.update_many.return_value.matched_count = 2
    monkeypatch.setattr(producer, "_db", lambda: db)
    monkeypatch.setattr(producer, "_user_id", lambda: "u")
    result = json.loads(asyncio.run(producer.create_project_from_fragments(
        "Loop", ids, "Same motif", ["same_song_candidate"],
    )))
    session.with_transaction.assert_called_once()
    assert fragments.find.call_args.kwargs["session"] is session
    if raced:
        assert result["already_grouped"] and result["project_id"] == existing
        projects.insert_one.assert_not_called()
        fragments.update_many.assert_not_called()
    else:
        assert projects.insert_one.call_args.kwargs["session"] is session
        assert fragments.update_many.call_args.kwargs["session"] is session
        assert fragments.update_many.call_args.args[0]["project_id"] == {"$exists": False}


def test_ambiguous_tempo_is_not_a_conflict_and_mood_is_not_author_intent(case):
    from agents import memory

    case.clip.update(audio_features={
        "duration_sec": 4, "rhythm": {"confidence": "ambiguous", "tracker_bpm": 39.8,
                                       "pulse_bpm": 119.4},
        "pitch_evidence": {"intervals": [3, 4, -7, 5, -3, 5, -7]},
    }, emotions=["euphoric"])
    case.other.update(audio_features={
        "duration_sec": 3.3, "rhythm": {"confidence": "medium", "tracker_bpm": 123,
                                         "pulse_bpm": 120},
        "pitch_evidence": {"intervals": [7, 5, -5, -7, 7, 5]},
    }, bpm=123, emotions=["fearful"])
    signals = memory._compute_pairwise_signals(case.clip, case.other)
    assert signals["tempo_match"] is None
    assert signals["shared_interval_run"] == 1
    assert signals["similar_attack_rate"] is True
    case.other["computed_signals"].update(signals)
    case.proposed.update(decision="no_group", members=[])
    assert case.run()["decision"] == "no_group"
    for _, _, message in case.calls:
        assert "39.8" not in message and "euphoric" not in message and "fearful" not in message
        assert "shared_interval_run" in message and "17.4" in message
    assert case.clip["emotions"] == ["euphoric"]


def test_artist_corrections_win_and_transposed_motif_survives(case):
    from agents import memory

    case.clip.update(user_edited_fields=["emotions", "bpm"], emotions=["restless"], bpm=120)
    case.clip["audio_features"] = {
        "duration_sec": 4, "rhythm": {"confidence": "ambiguous", "tracker_bpm": 39.8},
        "pitch_evidence": {"intervals": [3, 4, -7, 5, -3]},
    }
    case.other.update(bpm=120, audio_features={"pitch_evidence": {"intervals": [1, 3, 4, -7, 5]}})
    signals = memory._compute_pairwise_signals(case.clip, case.other)
    assert signals["tempo_match"] == 1
    assert signals["shared_interval_run"] == 4
    assert case.run()["decision"] == "new_project"
    assert "restless" in case.calls[0][2]


def test_slow_memory_does_not_restart_the_full_workflow(case, monkeypatch):
    from agents import compact

    monkeypatch.setattr(compact, "_ask", AsyncMock(side_effect=TimeoutError))
    assert case.run() == {}
    case.create.assert_not_awaited()


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("webm", ["low", "medium"])
@pytest.mark.parametrize("relationship", ["unrelated", "similar_emotion", "same_song_candidate"])
def test_unsubstantiated_short_pair_is_not_auto_linked(case, reverse, relationship, webm):
    """Replay measured evidence, including the conflicting warm proposal."""
    from agents import memory

    traces = [[3, 4, -7, 5, -3, 5, -7], [7, 5, -5, -7, 7, 5]]
    if reverse:
        traces.reverse()
    for doc, steps in zip((case.clip, case.other), traces):
        doc.update(audio_features={
            "duration_sec": 4 if len(steps) == 7 else 3.24,
            "rhythm": {"confidence": "ambiguous" if len(steps) == 7 else webm},
            "pitch_evidence": {"intervals": steps},
        })
    case.other["computed_signals"].update(memory._compute_pairwise_signals(case.clip, case.other))
    case.relations[0]["relationship"] = relationship
    # Even if Producer proposes a project, this pair has only one common step.
    assert case.run() == {}
    assert len(case.calls) == 2
    case.create.assert_not_awaited()
    # An actual abstention remains an agent decision and can be logged.
    case.proposed.update(decision="no_group", members=[])
    assert case.run()["decision"] == "no_group"


@pytest.mark.parametrize("exception", [ValueError("malformed response"), RuntimeError("429")])
def test_failed_compact_turn_does_not_trigger_a_second_chain(case, monkeypatch, exception):
    from agents import compact

    call = AsyncMock(side_effect=exception)
    monkeypatch.setattr(compact, "_ask", call)
    assert case.run() == {}
    call.assert_awaited_once()
    case.create.assert_not_awaited()


@pytest.mark.parametrize("context", ["creator", "loose", "lyrics", "shared", "long", "both_steady"])
def test_short_pair_guard_preserves_other_musical_context(case, context):
    from agents import compact

    for doc, steps in [(case.clip, [2, 4, -1, 5]), (case.other, [-3, -4, 2, 1])]:
        doc.update(audio_features={
            "duration_sec": 4, "pitch_evidence": {"intervals": steps},
            "rhythm": {"confidence": "low"},
        })
    if context == "both_steady":
        for doc in (case.clip, case.other):
            doc["audio_features"]["rhythm"]["confidence"] = "medium"
    if context == "creator":
        case.clip.update(user_edited_fields=["tags"])
    if context == "lyrics":
        case.clip["raw_text"] = "rain on the window"
    if context == "shared":
        case.other["audio_features"]["pitch_evidence"]["intervals"] = [2, 4, -1, 5]
    if context == "long":
        case.clip["audio_features"]["duration_sec"] = 46
    mode = "loose" if context == "loose" else "balanced"
    result = asyncio.run(compact.group_new_recording(case.db, "u", case.source, case.clip, mode))
    assert result["decision"] == "new_project"
    case.create.assert_awaited_once()


@pytest.mark.parametrize("valid_vote", [False, True])
def test_auto_grouping_runs_one_chain_and_logs_only_actual_votes(case, monkeypatch, valid_vote):
    from agents import _runner
    from api.pipeline.grouping import memory_and_project

    monkeypatch.setenv("POCKET_COMPACT_GROUPING", "1")
    monkeypatch.setenv("POCKET_GROUPING_MODE", "hybrid")
    full = MagicMock(side_effect=AssertionError("second inference chain"))
    record = MagicMock()
    monkeypatch.setattr(_runner, "_get_runner", full)
    monkeypatch.setattr(fg, "prepare_hybrid", AsyncMock(return_value=fg.HybridContext(None)))
    monkeypatch.setattr(fg, "record_hybrid_outcome", record)
    case.db["user_settings"].find_one.return_value = case.clip
    case.relations[0]["relationship"] = "unrelated"
    if valid_vote:
        case.proposed.update(decision="no_group", members=[])
    asyncio.run(memory_and_project(case.db, "u", case.source, [.1], 0, skip_if_grouped=True))
    assert [name for name, *_ in case.calls] == ["memory", "producer"]
    full.assert_not_called()
    assert record.call_count == int(valid_vote)
    case.create.assert_not_awaited()

@pytest.mark.parametrize("failed", [False, True])
def test_reverse_pair_shares_one_attempt_across_workers(case, monkeypatch, failed):
    import threading

    from agents import compact, memory

    saved = {}
    lock = threading.Lock()

    def claim(query, update):
        with lock:
            assert query["user_id"] == "u"
            assert query["_id"] == ObjectId(max(case.source, case.neighbour))
            other_key, expiry = query["$or"]
            allowed = (saved.get("key") != other_key["auto_pair.key"]["$ne"] or
                       saved["until"] <= expiry["auto_pair.until"]["$lte"])
            if allowed:
                saved.update(update["$set"]["auto_pair"])
            return SimpleNamespace(matched_count=int(allowed))

    async def lookup(fid, **kwargs):
        peer = case.other if fid == case.source else case.clip
        return json.dumps({"neighbors": [{**peer, "score": .8, "computed_signals": {}}],
                           "threshold_applied": .55})

    case.db["fragments"].update_one.side_effect = claim
    case.proposed.update(decision="no_group", members=[])
    monkeypatch.setattr(memory, "search_neighbours", lookup)
    ask = AsyncMock(side_effect=TimeoutError if failed else case.ask)
    monkeypatch.setattr(compact, "_ask", ask)

    async def race():
        await asyncio.gather(*(
            compact.group_new_recording(case.db, "u", doc["_id"], doc, "balanced")
            for doc in (case.clip, case.other)
        ))

    asyncio.run(race())
    calls = 1 if failed else 2
    assert ask.await_count == calls
    case.clip["tags"] = ["edited"]
    case.run()
    assert ask.await_count == 2 * calls
    saved["until"] = 0
    case.run()
    assert ask.await_count == 3 * calls
    case.create.assert_not_awaited()

@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("aligned", [False, True])
def test_voice_and_backing_need_specific_evidence(case, aligned, reverse):
    import numpy as np

    from agents import memory
    from ranking import beat_sync

    # Different modal lines over the same changing harmony and syncopated attacks.
    rng = np.random.default_rng(508)
    hits = rng.choice(410, size=36, replace=False)
    notes = np.repeat([0, 5, 9, 7, 0, 2, 4, 7, 9, 0], 44)[:431]
    for idx, doc in enumerate((case.clip, case.other)):
        voice = idx == int(reverse)
        onset = np.zeros(431)
        onset[hits] = 1
        chroma = np.eye(12)[notes].T
        if not voice:
            chroma = chroma + np.roll(chroma, 7, axis=0)
            if not aligned:
                chroma = np.roll(chroma, 3, axis=0)
                onset = np.roll(onset, 35)
        frames = beat_sync.Frames(chroma, onset, np.ones(431), np.arange(431)*512/22050, 10.)
        doc.update(tags=["lead vocals"] if voice else ["acoustic guitar"],
                   audio_features={"duration_sec": 10, "rhythm": {"confidence": "low"},
                                   "pitch_evidence": {"intervals": [2, 3, -5, 2] if voice
                                                      else [4, 3, -7, 4]}},
                   representations={"beat_frames": beat_sync.encode_frames(frames)})
    signals = memory._compute_pairwise_signals(case.clip, case.other)
    assert signals["shared_interval_run"] < 2
    assert signals["voice_and_backing"]["coordinated_changes"] is aligned
    case.other["computed_signals"].update(signals)
    result = case.run()
    assert bool(result.get("project_id")) is aligned
    assert all("voice_and_backing" in msg and "beat_frames" not in msg for _, _, msg in case.calls)


def test_missing_frames_never_invent_a_musical_link(case):
    from agents import memory

    case.clip["tags"] = ["主唱"]
    case.other["tags"] = ["钢琴伴奏"]
    cue = memory._compute_pairwise_signals(case.clip, case.other)["voice_and_backing"]
    assert cue["coordinated_changes"] is None
    case.clip["tags"] = ["no vocals"]
    assert memory._compute_pairwise_signals(case.clip, case.other).get("voice_and_backing") is None

def test_frame_lookup_for_complementary_roles_is_scoped_and_optional(case, monkeypatch):
    from agents import memory

    db = case.db
    monkeypatch.setattr(memory, "_user_id", lambda: "u")
    monkeypatch.setattr(memory, "_db", lambda: db)
    monkeypatch.setenv("POCKET_GROUPING_MODE", "llm")
    collection = db["fragments"]
    case.clip["tags"] = ["humming"]
    case.other["tags"] = ["piano"]
    collection.find.side_effect = RuntimeError("frame lookup failed")
    result = asyncio.run(memory.enrich_neighbors_with_signals(case.source, [case.other]))
    query, projection = collection.find.call_args.args
    assert query["user_id"] == "u" and projection == {"representations.beat_frames": 1}
    assert set(query["_id"]["$in"]) == {ObjectId(case.source), ObjectId(case.neighbour)}
    assert result[0]["computed_signals"]["voice_and_backing"]["coordinated_changes"] is None
    case.other["tags"] = ["vocal harmony"]
    asyncio.run(memory.enrich_neighbors_with_signals(case.source, [case.other]))
    collection.find.assert_called_once()

@pytest.mark.parametrize("turn", [0, 1])
def test_token_limit_does_not_authorize_a_project_even_if_json_parses(case, monkeypatch, turn):
    from google.adk.models.google_llm import Gemini
    from google.adk.models.llm_response import LlmResponse
    from google.genai import types

    from agents import compact

    responses = [{"analysis": case.relations}, case.proposed]
    calls = []

    async def model(self, llm_request, stream=False):
        index = len(calls)
        calls.append(index)
        reason = types.FinishReason.MAX_TOKENS if index == turn else types.FinishReason.STOP
        part = types.Part(text=json.dumps(responses[index]))
        yield LlmResponse(
            content=types.Content(role="model", parts=[part]), finish_reason=reason,
        )

    monkeypatch.setattr(Gemini, "generate_content_async", model)
    # Exercise the real ADK runner in place of the fixture's scripted answers.
    monkeypatch.setattr(compact, "_ask", case.real_ask)
    assert case.run() == {}
    assert calls == list(range(turn + 1))
    case.create.assert_not_awaited()

@pytest.mark.parametrize("relation,allowed", [("unrelated", False), ("same_song_candidate", True)])
def test_handoff_states_the_permitted_members_and_keeps_the_veto(case, relation, allowed):
    case.relations[0]["relationship"] = relation
    case.other["computed_signals"]["voice_and_backing"] = {"coordinated_changes": True}
    result = case.run()
    assert bool(result.get("project_id")) == allowed
    message = case.calls[1][2]
    assert "Eligible indices: " + ("[0]" if allowed else "[]") in message
    if not allowed:
        case.create.assert_not_awaited()


def test_blank_memory_evidence_is_not_an_approval(case):
    case.relations[0]["evidence"] = "   "
    assert case.run() == {}
    assert len(case.calls) == 1
    case.create.assert_not_awaited()



@pytest.mark.parametrize("mode,phrase,allowed", [
    ("balanced", None, False), ("balanced", 5., True), ("strict", 5., False),
])
def test_musical_theme_with_different_intervals_needs_shared_accents(case, mode, phrase, allowed):
    from agents import compact

    for doc, notes in [(case.clip, [2, -3, 2, 1]), (case.other, [4, 3, -7, 5])]:
        doc["audio_features"] = {"duration_sec": 10, "rhythm": {"confidence": "low"},
                                 "pitch_evidence": {"intervals": notes}}
    case.other["computed_signals"]["voice_and_backing"] = {
        "coordinated_changes": True, "shared_rhythm_seconds": phrase,
    }
    case.relations[0]["relationship"] = "related_theme"
    result = asyncio.run(compact.group_new_recording(case.db, "u", case.source, case.clip, mode))
    assert bool(result.get("project_id")) == allowed
    assert compact._agents()[1].output_schema is compact.Proposal



def test_oversized_automatic_prompt_cannot_escalate_to_full_runner(case):
    case.clip["tags"] = ["long" * 9000]
    assert case.run() == {}
    assert not case.calls



@pytest.mark.parametrize("relationship,mode,allowed", [
    ("unrelated", "balanced", False),
    ("related_theme", "strict", False),
    ("related_theme", "balanced", True),
    ("same_song_candidate", "strict", True),
])
def test_adk_handoff_exposes_only_the_permitted_decision(case, monkeypatch,
                                                        relationship, mode, allowed):
    from google.adk.models.google_llm import Gemini
    from google.adk.models.llm_response import LlmResponse
    from google.genai import types

    from agents import compact

    case.relations[0].update(relationship=relationship, evidence="Shared accent phrase")
    case.other["computed_signals"]["voice_and_backing"] = {
        "coordinated_changes": True, "shared_rhythm_seconds": 8.27,
    }
    if not allowed:
        case.proposed.update(decision="no_group", members=[], title="", action="", minutes=0)
    responses = [{"analysis": case.relations}, case.proposed]
    requests = []

    async def model(self, llm_request, stream=False):
        requests.append(llm_request.config)
        part = types.Part(text=json.dumps(responses[len(requests) - 1]))
        yield LlmResponse(content=types.Content(role="model", parts=[part]))

    monkeypatch.setattr(Gemini, "generate_content_async", model)
    monkeypatch.setattr(compact, "_ask", case.real_ask)
    result = asyncio.run(compact.group_new_recording(case.db, "u", case.source, case.clip, mode))
    assert result["decision"] == ("new_project" if allowed else "no_group")
    assert len(requests) == 2
    assert all(r.http_options.retry_options.attempts == 1 for r in requests)
    assert requests[1].response_schema is (compact.Proposal if allowed else compact.Separate)
    assert requests[1].max_output_tokens == (2048 if allowed else 768)
    if not allowed:
        assert set(requests[1].response_schema.model_fields) == {"decision", "narrative"}
    assert compact._agents()[1].output_schema is compact.Proposal
    assert case.create.await_count == int(allowed)


def test_compact_rules_do_not_request_a_second_output_format():
    from agents import compact

    prompt = compact._agents()[0].static_instruction
    assert "## Output schema" not in prompt
    assert "Filter these out" not in prompt
    assert "repeated_alignment" in prompt
    assert "similarity >= 0.85" in prompt


def test_excessive_memory_text_stops_before_second_call(case):
    case.relations[0]["evidence"] = "长" * 1200
    assert case.run() == {}
    assert len(case.calls) == 1
    case.create.assert_not_awaited()


def test_rejection_needs_only_a_short_explanation(case):
    case.relations[0]["relationship"] = "unrelated"
    case.proposed.clear()
    case.proposed.update(decision="no_group", narrative="No shared phrase.")
    assert case.run() == case.proposed
    assert len(case.calls) == 2


def test_rejection_cannot_smuggle_a_member(case):
    case.relations[0]["relationship"] = "unrelated"
    case.proposed.update(decision="no_group", members=[0])
    assert case.run() == {}
    case.create.assert_not_awaited()


@pytest.mark.parametrize("relation,mode,allowed", [
    ("related_theme", "strict", False), ("unrelated", "balanced", False),
    ("related_theme", "balanced", True), ("similar_emotion", "balanced", False),
])
def test_alignment_support_is_limited_to_a_musical_theme(case, relation, mode, allowed):
    from agents import compact

    for doc, notes in [(case.clip, [2, -3, 2, 1]), (case.other, [4, 3, -7, 5])]:
        doc["audio_features"] = {"duration_sec": 10, "rhythm": {"confidence": "low"},
                                 "pitch_evidence": {"intervals": notes}}
    case.other["computed_signals"]["voice_and_backing"] = {
        "coordinated_changes": True, "repeated_alignment": True,
    }
    case.relations[0]["relationship"] = relation
    result = asyncio.run(compact.group_new_recording(case.db, "u", case.source, case.clip, mode))
    assert bool(result.get("project_id")) is allowed
    if not allowed:
        assert "Exclusions:" in case.calls[-1][2]


def test_each_turn_checks_actual_handoff_size(case, monkeypatch):
    from agents import compact

    monkeypatch.setattr(compact, "hybrid_prompt_block", lambda _: "")
    monkeypatch.setattr(compact, "edit_context_enabled", lambda: False)
    monkeypatch.setattr(compact, "_MAX_EVIDENCE_CHARS", 800)
    case.relations[0]["evidence"] = "y" * 470
    assert case.run() == {}
    assert len(case.calls) == 1
    case.create.assert_not_awaited()


@pytest.mark.parametrize("proposed,allowed", [([4], True), ([1, 4], False), ([0], False)])
def test_six_candidates_keep_indices_after_sort(case, monkeypatch, proposed, allowed):
    from agents import memory

    case.clip["audio_features"] = {
        "duration_sec": 10, "rhythm": {"confidence": "low"},
        "pitch_evidence": {"intervals": [2, -3, 2, 1]},
    }
    peers = [
        {**case.other, "_id": str(ObjectId()), "score": .83 - .01 * i,
         "audio_features": {"duration_sec": 10, "rhythm": {"confidence": "low"},
                            "pitch_evidence": {"intervals": [4, 3, -7, 5]}},
         "computed_signals": {"voice_and_backing": {
             "coordinated_changes": True, "repeated_alignment": i in (0, 4),
         }}}
        for i in range(6)
    ]
    monkeypatch.setattr(memory, "search_neighbours", AsyncMock(return_value=json.dumps({
        "neighbors": peers[::-1], "threshold_applied": .55,
    })))
    case.db["fragments"].find.return_value = [case.clip, *peers]
    case.relations[:] = [
        {"index": i, "relationship": "related_theme" if i else "unrelated",
         "evidence": "检查主唱与伴奏的重音变化。"}
        for i in reversed(range(6))
    ]
    case.proposed["members"] = proposed
    result = case.run()
    assert "Eligible indices: [4]" in case.calls[1][2]
    assert bool(result.get("project_id")) is allowed
    if allowed:
        assert case.create.await_args.kwargs["fragment_ids"] == [case.source, peers[4]["_id"]]
    else:
        case.create.assert_not_awaited()
