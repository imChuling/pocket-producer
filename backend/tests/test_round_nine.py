"""Checks for ambiguous meter, provider deadlines and repeated intent requests."""
import asyncio
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import MagicMock

import numpy as np
import pytest


@pytest.mark.parametrize("raw,interval", [(39.8, .5), (60, .5), (90, 1/3), (120, 1.)])
def test_competing_metrical_levels_are_not_relabelled(raw, interval):
    from tools.audio_features import rhythm_evidence

    result = rhythm_evidence(raw, np.arange(1, 9) * interval, np.arange(6) * 60 / raw)
    assert result["confidence"] == "ambiguous"
    assert result["tracker_bpm"] == raw
    assert result["pulse_bpm"] == pytest.approx(60 / interval, abs=.1)


def test_two_beats_cannot_overrule_seven_attacks():
    from tools.audio_features import rhythm_evidence

    rhythm = rhythm_evidence(39.8, [.51, 1.02, 1.53, 2.02, 2.53, 3.02, 3.53], [1.04, 2.53])
    assert rhythm["confidence"] == "ambiguous"
    assert 118 < rhythm["pulse_bpm"] < 122


def test_sparse_and_irregular_takes_do_not_create_a_pulse():
    from tools.audio_features import rhythm_evidence

    for onsets in ([], [1], [.5, 1, 1.5], [.2, .5, .8, 1.7, 2.2, 2.91]):
        rhythm = rhythm_evidence(123, onsets, [.5, 1, 1.5])
        assert rhythm["confidence"] == "low"
        assert rhythm["pulse_bpm"] is None


@pytest.mark.parametrize("bpm", [60, 90, 120, 150, 180])
def test_consistent_pulse_across_tempos(bpm):
    from tools.audio_features import rhythm_evidence

    onsets = np.arange(1, 15) * 60 / bpm + np.tile([.01, -.01], 7)
    result = rhythm_evidence(bpm, onsets, np.arange(1, 15) * 60 / bpm)
    assert result["confidence"] == "high"
    assert abs(result["pulse_bpm"] - bpm) < 1


def test_simultaneous_intents_share_a_provider_call(monkeypatch):
    from ranking import intent

    def generate(**kwargs):
        time.sleep(.07)
        return SimpleNamespace(text=json.dumps({"tags": ["warm"], "roles": ["bass"]}))

    model = MagicMock()
    model.generate_content.side_effect = generate
    monkeypatch.setattr(intent, "_get_genai_client", lambda: SimpleNamespace(models=model))
    monkeypatch.setattr(intent, "_cache", {})
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(intent.parse_intent, ["warm  BASS", "Warm bass"] * 2))
    assert all(r and r.tags == ["warm"] for r in results)
    model.generate_content.assert_called_once()
    config = model.generate_content.call_args.kwargs["config"]
    assert config.http_options.timeout <= 4000
    assert config.http_options.retry_options.attempts == 1


def test_tagging_deadline_expires_once_even_when_worker_still_busy(monkeypatch):
    from api.pipeline import tagging

    finished = threading.Event()
    def generate(**kwargs):
        finished.wait(.6)
        return SimpleNamespace(text='{"tags": ["late"]}')

    model = MagicMock()
    model.generate_content.side_effect = generate
    monkeypatch.setattr(tagging, "get_genai_client", lambda: SimpleNamespace(models=model))
    monkeypatch.setattr(tagging, "AUDIO_TIMEOUT_SECONDS", .06)

    async def run():
        try:
            result = await tagging.tag_fragment_direct("", audio_gcs_uri="gs://test/x.wav")
            assert result is None and not finished.is_set()
        finally:
            finished.set()

    asyncio.run(asyncio.wait_for(run(), timeout=.4))
    model.generate_content.assert_called_once()
    options = model.generate_content.call_args.kwargs["config"].http_options
    assert 0 < options.timeout <= 60
    assert options.retry_options.attempts == 1


def test_rate_limit_falls_back_without_extra_paid_attempts(monkeypatch):
    from api.pipeline import tagging

    model = MagicMock()
    model.generate_content.side_effect = RuntimeError("429 RESOURCE_EXHAUSTED")
    monkeypatch.setattr(tagging, "get_genai_client", lambda: SimpleNamespace(models=model))
    assert asyncio.run(asyncio.wait_for(
        tagging.tag_fragment_direct("", audio_gcs_uri="gs://test/clip.wav"), timeout=.5,
    )) is None
    model.generate_content.assert_called_once()
