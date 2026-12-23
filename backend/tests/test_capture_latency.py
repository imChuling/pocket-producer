import asyncio
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest


@pytest.mark.parametrize("suffix", [".wav", ".webm"])
def test_single_decode_preserves_both_original_sample_rates(monkeypatch, tmp_path, suffix):
    import shutil
    import subprocess

    import librosa
    import numpy as np
    import soundfile

    from tools.recording import Recording

    path = tmp_path / "sample.wav"
    t = np.arange(48000) / 48000
    soundfile.write(path, np.column_stack([np.sin(t * 800), np.cos(t * 432)]), 48000)
    if suffix == ".webm":
        if not shutil.which("ffmpeg"):
            pytest.skip("requires FFmpeg")
        subprocess.run([
            "ffmpeg", "-loglevel", "error", "-i", str(path), "-c:a", "opus",
            "-strict", "experimental", str(path.with_suffix(suffix)),
        ], check=True)
        path = path.with_suffix(suffix)
    client = MagicMock()
    download = client.bucket.return_value.blob.return_value.download_to_filename
    download.side_effect = lambda dest: shutil.copyfile(path, dest)
    monkeypatch.setattr("api._clients.get_gcs_client", lambda: client)
    recording = Recording("gs://test/" + path.name)
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(recording.samples, [22050, 44100]))
    assert download.call_count == 1
    for sr, y in zip((22050, 44100), results):
        original, _ = librosa.load(str(path), sr=sr, mono=True)
        np.testing.assert_array_equal(y, original)


def test_audio_tagging_config_and_input(monkeypatch):
    from api.pipeline import tagging

    model = MagicMock()
    model.generate_content.return_value = SimpleNamespace(text='{"tags":["percussion"]}')
    monkeypatch.setattr(tagging, "get_genai_client", lambda: SimpleNamespace(models=model))
    monkeypatch.setenv("TAGGING_MODEL_AUDIO", "gemini-3-flash-preview")
    result = asyncio.run(tagging.tag_fragment_direct("", audio_gcs_uri="gs://test/clip.webm"))
    assert result["tags"] == ["percussion"]
    kwargs = model.generate_content.call_args.kwargs
    assert kwargs["contents"][0].file_data.file_uri == "gs://test/clip.webm"
    assert kwargs["config"].thinking_config.thinking_level == "MINIMAL"
    assert kwargs["config"].seed == 17
    monkeypatch.setenv("TAGGING_MODEL_AUDIO", "other-model")
    asyncio.run(tagging.tag_fragment_direct("", audio_gcs_uri="gs://test/clip.webm"))
    assert model.generate_content.call_args.kwargs["config"].thinking_config is None


def test_only_compact_memory_uses_fast_classification(monkeypatch):
    from agents import compact

    monkeypatch.setattr(compact.memory.memory_agent, "model", "gemini-3-flash-preview")
    memory, producer = compact._agents.__wrapped__()
    assert memory.generate_content_config.thinking_config.thinking_level == "MINIMAL"
    assert producer.generate_content_config.thinking_config is None
    assert memory.generate_content_config.seed == producer.generate_content_config.seed == 17
    assert producer.generate_content_config.temperature == 0.2


def test_notifications_resolve_in_one_user_scoped_batch():
    from bson import ObjectId

    from api.routes.notifications import _list_notifications_sync

    own, other = ObjectId(), ObjectId()
    notes = MagicMock()
    projects = MagicMock()
    notes.find.return_value.sort.return_value.limit.return_value = [
        {"_id": ObjectId(), "sleeping_project_id": key}
        for key in [str(own), str(own), str(other), "invalid"]
    ]
    projects.find.return_value = [{"_id": own, "title": "Bass sketch"}]
    items = _list_notifications_sync({"notifications": notes, "projects": projects}, "me")
    assert projects.find.call_count == 1
    query = projects.find.call_args.args[0]
    assert query["user_id"] == "me" and set(query["_id"]["$in"]) == {own, other}
    assert [n.get("sleeping_project_title") for n in items["notifications"]] == [
        "Bass sketch", "Bass sketch", None, None,
    ]


def test_feature_warmup_starts_independently_of_text(monkeypatch):
    from api import main
    from ranking.adapters import shared

    monkeypatch.setattr(shared, "warming", False)
    from tools import analysis_startup

    monkeypatch.setattr(analysis_startup, "gate", analysis_startup.Startup())
    starts = []
    monkeypatch.setenv("POCKET_WARM_FEATURES", "1")
    monkeypatch.delenv("AUDIO_SERVICE_URL", raising=False)
    monkeypatch.setenv("POCKET_ENABLE_CLAP", "1")
    monkeypatch.setattr(main, "threading", SimpleNamespace(Thread=lambda **kw: SimpleNamespace(
        start=lambda: starts.append(kw["name"])
    )))
    main._warm_clap_in_background()
    assert starts == ["clap-warmup", "analysis-warmup"]

def test_audio_prompts_keep_taxonomy_without_sample_lyrics():
    from agents import compact
    from api.pipeline import tagging

    audio = tagging._load_tagging_skill_context(audio=True)
    text = tagging._load_tagging_skill_context(audio=False)
    assert "waiting for the rain" in text
    assert "waiting for the rain" not in audio
    assert "melodic_motif" in audio and "melancholy" in audio
    assert "needs_user_input" not in audio
    memory, _ = compact._agents.__wrapped__()
    assert "waiting for the rain" not in memory.static_instruction
    assert "Conservative bias" in memory.static_instruction


@pytest.mark.parametrize("voice,words,expected", [
    ("instrumental", "invented lyric", None),
    ("wordless", None, None),
    ("unclear", "invented lyric", None),
    ("words", "a real phrase", "a real phrase"),
])
def test_only_intelligible_words_become_lyric_evidence(monkeypatch, voice, words, expected):
    import json

    from api.pipeline import tagging

    model = MagicMock()
    model.generate_content.return_value = SimpleNamespace(text=json.dumps({
        "voice": voice, "transcript": words, "themes": ["a story"], "tags": ["melody"],
    }))
    monkeypatch.setattr(tagging, "get_genai_client", lambda: SimpleNamespace(models=model))
    result = asyncio.run(tagging.tag_fragment_direct("", audio_gcs_uri="gs://test/clip.webm"))
    assert result["transcript"] == expected
    assert result["themes"] == (["a story"] if expected else [])
    assert "voice" not in result
    assert "voice" in model.generate_content.call_args.kwargs["config"].response_schema["required"]

@pytest.mark.parametrize("tag", ["vocal riff", "lyric fragment"])
def test_instrumental_contradiction_requests_measured_fallback(monkeypatch, tag):
    import json

    from api.pipeline import tagging

    model = MagicMock()
    model.generate_content.return_value = SimpleNamespace(text=json.dumps({
        "voice": "instrumental", "transcript": None, "tags": [tag],
    }))
    monkeypatch.setattr(tagging, "get_genai_client", lambda: SimpleNamespace(models=model))
    assert asyncio.run(tagging.tag_fragment_direct("", audio_gcs_uri="gs://test/a.webm")) is None

def test_startup_wait_is_bounded_and_failure_releases_all_consumers():
    from tools.analysis_startup import Startup

    gate = Startup()
    assert gate.wait_features(timeout=0)
    gate.begin()
    assert not gate.wait_features(timeout=.01)
    assert not gate.wait_import(timeout=.01)
    gate.imported()
    assert gate.wait_import(timeout=0)
    with pytest.raises(ValueError):
        gate.warm(lambda: (_ for _ in ()).throw(ValueError("cold")))
    assert gate.wait_features(timeout=0)


def test_native_preview_does_not_load_librosa_or_torch():
    import subprocess
    import sys
    from pathlib import Path

    subprocess.run([sys.executable, "-c", """
import sys
import numpy as np
from tools.recording import Recording
rec = Recording('gs://bucket/example.wav')
rec._decoded = (np.zeros(40001, dtype=np.float32), 44100)
assert rec.evidence()['intervals'] == []
assert len(rec.samples(22050)) == 20001
assert not {'librosa', 'numba', 'torch'} & sys.modules.keys()
"""], cwd=Path(__file__).resolve().parents[1], check=True)
