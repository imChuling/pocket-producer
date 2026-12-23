"""First-save scheduling and supporting evidence for complementary parts."""
import asyncio
import threading

import numpy as np
import pytest

from api.pipeline import validation
from tools.part_evidence import complementary_roles, voice_and_backing


def test_container_starts_only_one_reader_before_lifespan(monkeypatch):
    from api import _clients, bootstrap, main

    calls = []
    monkeypatch.setenv("POCKET_WARM_FEATURES", "1")
    monkeypatch.setattr(validation, "prime_webm", lambda: calls.append("reader"))
    monkeypatch.setattr(main, "_ping_mongo", lambda: None)
    monkeypatch.setattr(main, "_warm_clap_in_background", lambda: None)
    monkeypatch.setattr(_clients, "get_gcs_client", lambda: None)
    monkeypatch.setattr(main, "get_genai_client", lambda: None)
    app = bootstrap.create_app()
    app.state.webm_worker.join(1)
    assert calls == ["reader"]

    async def run():
        async with main.lifespan(app):
            pass

    asyncio.run(run())
    assert calls == ["reader"] and app.state.webm_worker is None


def test_decoder_launch_overlaps_database_wait(monkeypatch):
    from api import _clients, main

    ready = threading.Event()
    observed = []

    def ping():
        observed.append(ready.wait(.5))

    monkeypatch.setenv("POCKET_WARM_FEATURES", "1")
    monkeypatch.setattr(main, "_ping_mongo", ping)
    monkeypatch.setattr(validation, "prime_webm", ready.set)
    monkeypatch.setattr(main, "_warm_clap_in_background", lambda: observed.append("analysis"))
    monkeypatch.setattr(_clients, "get_gcs_client", lambda: None)
    monkeypatch.setattr(main, "get_genai_client", lambda: None)

    async def run():
        async with main.lifespan(main.app):
            assert observed == [True, "analysis"]

    asyncio.run(run())


def test_late_startup_worker_does_not_launch_an_unused_process(monkeypatch):
    validation.close_decoder()
    monkeypatch.setattr(validation.subprocess, "Popen", lambda *a, **k: pytest.fail("late spawn"))
    try:
        assert validation._claim_decoder() is None
        validation.prime_webm()
    finally:
        validation.close_decoder()


@pytest.mark.parametrize("tag", [
    "backing vocals", "vocal chops", "no lead vocals", "vocal-free", "无人声", "和声伴唱",
])
def test_nonlead_tags_are_not_evidence_for_lead_and_backing(tag):
    assert not complementary_roles({"type": "audio", "tags": [tag]},
                                   {"type": "audio", "tags": ["guitar"]})


def test_alignment_evidence_requires_two_sections_and_changing_harmony():
    from ranking.beat_sync import Frames, encode_frames

    rng = np.random.default_rng(130)
    n = 431
    attacks = np.zeros(n)
    attacks[rng.choice(n, 32, replace=False)] = 1
    chroma = np.eye(12)[np.repeat([0, 5, 9, 7, 0, 2, 4, 7, 9, 0], 44)[:n]].T

    def doc(role, x, c):
        clip = Frames(c, x, np.ones(n), np.arange(n)*512/22050, 10.)
        return {"type": "audio", "tags": [role],
                "representations": {"beat_frames": encode_frames(clip)}}

    a = doc("lead vocals", attacks, chroma)
    b = doc("piano", np.roll(attacks, 1), chroma + np.roll(chroma, 7, axis=0))
    cue = voice_and_backing(a, b)
    assert cue["repeated_alignment"] is True
    assert cue == voice_and_backing(b, a)
    truncated = attacks.copy()
    truncated[210:] = 0
    for x, c in [(truncated, chroma), (attacks, np.ones_like(chroma))]:
        assert not voice_and_backing(a, doc("piano", x, c)).get("repeated_alignment")


@pytest.mark.parametrize("part,voice,tags,other,match", [
    ("lead_vocal", "words", ["melody"], "piano", True),
    ("lead_vocal", "wordless", ["melody"], "guitar", True),
    ("accompaniment", "instrumental", ["soft pad"], "singing", True),
    ("mixed", "words", ["vocals"], "guitar", False),
    ("other", "words", ["vocals"], "guitar", False),
    ("unclear", "unclear", ["vocals"], "piano", False),
    ("lead_vocal", "unclear", ["vocals"], "piano", False),
    ("lead_vocal", "words", ["guitar"], "piano", False),
    ("lead_vocal", "words", ["backing vocals"], "piano", False),
    ("accompaniment", "wordless", ["guitar"], "singing", False),
])
def test_audio_role_survives_generic_tags_but_not_conflicts(monkeypatch, part, voice, tags,
                                                          other, match):
    import json
    from types import SimpleNamespace
    from unittest.mock import MagicMock

    from api.pipeline import tagging

    model = MagicMock()
    model.generate_content.return_value = SimpleNamespace(text=json.dumps({
        "part": part, "voice": voice, "tags": tags,
        "transcript": "sun and moon" if voice == "words" else None,
    }))
    monkeypatch.setattr(tagging, "get_genai_client", lambda: SimpleNamespace(models=model))
    result = asyncio.run(tagging.tag_fragment_direct("", audio_gcs_uri="gs://test/take"))
    assert "part" in model.generate_content.call_args.kwargs["config"].response_schema["required"]
    doc = {"type": "audio", **result}
    assert complementary_roles(doc, {"type": "audio", "tags": [other]}) is match
    doc.update(tags=["texture"], user_edited_fields=["tags"])
    assert not complementary_roles(doc, {"type": "audio", "tags": [other]})


def test_unfinished_transcript_cannot_supply_role_evidence(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import MagicMock

    from api.pipeline import tagging

    model = MagicMock()
    model.generate_content.return_value = SimpleNamespace(
        text='{"tags":["lead vocals"],"part":"lead_vocal","voice":"words","transcript":"a',
    )
    monkeypatch.setattr(tagging, "get_genai_client", lambda: SimpleNamespace(models=model))
    assert asyncio.run(tagging.tag_fragment_direct("", audio_gcs_uri="gs://test/a.webm")) is None
    assert model.generate_content.call_count == 1
