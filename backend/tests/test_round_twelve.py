"""Regression cases for browser recordings, rubato and provider limits."""
import asyncio
import io
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import MagicMock

import numpy as np
import pytest

from api.pipeline import validation
from tools.audio_features import rhythm_evidence


def webm(seconds):
    return subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "s16le", "-ar", "48000", "-ac", "1",
         "-i", "pipe:0", "-c:a", "opus", "-strict", "experimental", "-f", "webm", "pipe:1"],
        input=bytes(96000 * seconds), stdout=subprocess.PIPE, check=True,
    ).stdout


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="requires FFmpeg")
def test_first_browser_take_gets_an_exclusive_prestarted_decoder(monkeypatch):
    clips = [webm(n) for n in (1, 2)]
    validation.close_decoder()
    validation.warm_decoder()
    first = validation._decoder
    assert first.poll() is None
    spawn = MagicMock(wraps=subprocess.Popen)
    monkeypatch.setattr(subprocess, "Popen", spawn)

    def save(clip):
        return validation.inspect_upload_sync(io.BytesIO(clip), "take.webm", "audio/webm")

    try:
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(save, clips))
        assert [r["duration_sec"] for r in results] == pytest.approx([1, 2], abs=.02)
        assert spawn.call_count == 1
        assert validation._decoder is None and first.poll() == 0
        validation.warm_decoder()
        unused = validation._decoder
    finally:
        validation.close_decoder()
    assert unused.poll() is not None


def test_incomplete_tags_use_measured_fallback_even_when_json_is_valid(monkeypatch):
    from api.pipeline import tagging

    model = MagicMock()
    model.generate_content.return_value = SimpleNamespace(
        text='{"tags":["invented"]}', candidates=[SimpleNamespace(finish_reason="MAX_TOKENS")],
    )
    monkeypatch.setattr(tagging, "get_genai_client", lambda: SimpleNamespace(models=model))
    assert asyncio.run(tagging.tag_fragment_direct("", audio_gcs_uri="gs://test/take")) is None
    config = model.generate_content.call_args.kwargs["config"]
    assert config.max_output_tokens <= 2048
    assert config.http_options.retry_options.attempts == 1
    model.generate_content.assert_called_once()


def test_agent_requests_bound_output_and_transport():
    from agents import compact, memory, producer

    for agent in [*compact._agents(), memory.memory_agent, producer.producer_agent]:
        config = agent.generate_content_config
        assert 0 < config.max_output_tokens <= 4096
        assert config.http_options.retry_options.attempts == 1
        assert 0 < config.http_options.timeout <= 30000


def test_tempo_can_breathe_then_recover_without_monotone_drift():
    times = np.cumsum(.55 + .12*np.sin(np.linspace(0, 2*np.pi, 26)))
    result = rhythm_evidence(110, times, times)
    assert result.get("reason") == "timing_varies"
    assert result["confidence"] == "low"
    constant = np.arange(0., 16., .5)
    assert rhythm_evidence(120, constant, constant)["confidence"] == "high"
    swing = np.cumsum([.36, .64]*16)
    assert rhythm_evidence(60, swing, swing[1::2]).get("reason") != "timing_varies"


def test_shared_rhythm_needs_an_ordered_nonuniform_phrase():
    from tools.part_evidence import shared_rhythm_seconds

    voice = np.zeros(431)
    attacks = [15, 44, 61, 88, 132, 150, 176, 194, 224, 258, 300, 345, 377]
    voice[attacks] = 1
    assert shared_rhythm_seconds(voice, np.roll(voice, 2)) >= 7
    assert shared_rhythm_seconds(voice, np.roll(voice, 12)) is None
    click = np.zeros(431)
    click[::22] = 1
    assert shared_rhythm_seconds(click, click) is None
    assert shared_rhythm_seconds(voice, click) is None


def test_partial_grid_cannot_speak_for_an_untracked_active_first_half():
    times = np.concatenate((np.arange(0., 5.3, .21), np.arange(5.6, 12, .7)))
    beats = times[times >= 5.6]
    assert rhythm_evidence(86, times, beats).get("reason") == "partial_grid"
    # Leading silence does not count as evidence of wandering tempo.
    assert rhythm_evidence(86, beats, beats)["confidence"] == "high"



def test_regular_untracked_subdivisions_can_confirm_the_tempo():
    beats = np.arange(6., 12., .5)
    notes = np.arange(.1, 5.9, .25)
    times = np.concatenate((notes, beats))
    assert rhythm_evidence(120, times, beats)["confidence"] == "medium"



def test_between_note_fills_do_not_erase_a_shared_accent_phrase():
    from tools.part_evidence import shared_rhythm_seconds

    voice = np.zeros(431)
    voice[[13, 35, 68, 90, 136, 155, 197, 217, 253, 273, 310]] = 1
    guitar = np.roll(voice, 1)
    guitar[[25, 52, 80, 110, 178, 208, 240, 295]] = .4
    assert shared_rhythm_seconds(voice, guitar) >= 6
    assert shared_rhythm_seconds(guitar, voice) == shared_rhythm_seconds(voice, guitar)



@pytest.mark.parametrize("voice,tag,matched", [
    ("wordless", "melody", True), ("unclear", "melody", False),
    ("wordless", "no vocals", False), ("wordless", "piano", False),
    ("wordless", "humming", True), ("words", "spoken word", False),
])
def test_wordless_classification_survives_a_generic_tag(monkeypatch, voice, tag, matched):
    import json

    from api.pipeline import tagging
    from tools.part_evidence import complementary_roles

    model = MagicMock()
    model.generate_content.return_value = SimpleNamespace(text=json.dumps({
        "voice": voice, "tags": [tag], "themes": [], "transcript": None,
    }))
    monkeypatch.setattr(tagging, "get_genai_client", lambda: SimpleNamespace(models=model))
    result = asyncio.run(tagging.tag_fragment_direct("", audio_gcs_uri="gs://test/take"))
    source = {"type": "audio", "tags": (result or {}).get("tags", [])}
    assert complementary_roles(source, {"type": "audio", "tags": ["guitar"]}) is matched
    if tag == "humming":
        assert source["tags"] == [tag]



def test_nested_agent_turns_share_a_limit_but_not_across_creators():
    from agents import memory, producer
    from tools.generation import GenerationLimitError, grouping_budget

    async def run():
        async def turn(agent):
            agent.before_model_callback(callback_context=None, llm_request=None)
        with grouping_budget(2):
            await asyncio.create_task(turn(memory.memory_agent))
            await turn(producer.producer_agent)
            with pytest.raises(GenerationLimitError):
                await turn(memory.memory_agent)
        with grouping_budget(2):
            await turn(producer.producer_agent)

    asyncio.run(run())


def test_full_agent_rejects_partial_output_before_tool_execution():
    from agents import producer
    from tools.generation import GenerationLimitError

    with pytest.raises(GenerationLimitError):
        producer.producer_agent.after_model_callback(
            callback_context=SimpleNamespace(agent_name="producer"),
            llm_response=SimpleNamespace(finish_reason="MAX_TOKENS"),
        )
