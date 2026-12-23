"""Route tests for /api/ranking endpoints: auth, fallback, feedback storage."""

import time
from unittest.mock import MagicMock, patch

import pytest

FAKE_USER_ID = "test_user_123"


class StubCollection:
    def __init__(self):
        self.docs = []

    def insert_one(self, doc):
        self.docs.append(doc)
        result = MagicMock()
        result.inserted_id = "stub-id"
        return result

    def find_one(self, query, *args, **kwargs):
        for doc in self.docs:
            if all(doc.get(k) == v for k, v in query.items()):
                return doc
        return None

    def find_one_and_update(self, query, update, upsert=False, return_document=None):
        doc = self.find_one(query)
        if doc is None and upsert:
            doc = {**query, **update.get("$setOnInsert", {})}
            self.docs.append(doc)
        if doc is not None:
            for path, delta in update.get("$inc", {}).items():
                head, _, tail = path.partition(".")
                target = doc.setdefault(head, {}) if tail else doc
                key = tail or head
                target[key] = target.get(key, 0) + delta
        return doc

    def update_one(self, query, update):
        self.find_one_and_update(query, update)


class StubDB:
    def __init__(self):
        self._collections = {}

    def __getitem__(self, name):
        if name not in self._collections:
            self._collections[name] = StubCollection()
        return self._collections[name]

    def command(self, name):
        assert name == "ping"
        return {"ok": 1}


_stub_db = StubDB()


class _FakeMongo:
    def __getitem__(self, name):
        return _stub_db


@pytest.fixture(autouse=True)
def _reset_db():
    global _stub_db
    _stub_db = StubDB()


@pytest.fixture()
def anon_client():
    import api.deps

    original = api.deps._mongo
    api.deps._mongo = _FakeMongo()
    with patch("api.pipeline.get_genai_client", return_value=MagicMock()):
        from fastapi.testclient import TestClient

        from api.main import app

        yield TestClient(app)
        app.dependency_overrides.clear()
    api.deps._mongo = original


@pytest.fixture()
def auth_client(anon_client):
    import api.auth
    from api.main import app

    app.dependency_overrides[api.auth.verify_firebase_token] = lambda: FAKE_USER_ID
    yield anon_client
    app.dependency_overrides.clear()


def rank_payload(model_id: str = "rules-v1") -> dict:
    return {
        "session": {
            "project_id": "p1",
            "bpm": 120,
            "key": "A minor",
            "playhead_seconds": 10,
            "track_count": 2,
            "active_track_types": ["drums"],
            "recent_entity_ids": [],
            "text_intent": "dark bass",
        },
        "candidates": [
            {
                "fragment_id": "f1",
                "duration_seconds": 8,
                "bpm": 121,
                "key": "A minor",
                "tags": ["dark", "bass"],
                "created_at_iso": "2026-07-01T00:00:00Z",
                "audio_url": "/api/fragments/f1/audio",
            }
        ],
        "model_id": model_id,
        "limit": 3,
    }


def test_rank_requires_authenticated_user(anon_client):
    response = anon_client.post("/api/ranking/rank", json=rank_payload())
    assert response.status_code in (401, 422)  # missing header rejected


def test_rank_rejects_invalid_token(anon_client):
    response = anon_client.post(
        "/api/ranking/rank",
        json=rank_payload(),
        headers={"Authorization": "NotBearer x"},
    )
    assert response.status_code == 401


def test_rules_bypass_busy_audio_workers_and_still_log(auth_client):
    from api.routes import ranking

    with patch.object(ranking._rank_executor, "submit", side_effect=AssertionError), \
            patch.object(ranking, "_log_exposure", wraps=ranking._log_exposure) as logged:
        response = auth_client.post(
            "/api/ranking/rank", json=rank_payload(), headers={"Authorization": "Bearer fake"},
        )
    assert response.status_code == 200
    assert response.json()["model_id"] == "rules-v1" and not response.json()["fallback_used"]
    logged.assert_called_once()


def test_rules_skips_representation_lookup(auth_client):
    with patch("api.routes.ranking.attach_audio_embeddings", side_effect=AssertionError) as lookup:
        response = auth_client.post(
            "/api/ranking/rank", json=rank_payload(), headers={"Authorization": "Bearer fake"},
        )
    assert response.status_code == 200
    lookup.assert_not_called()
    assert _stub_db["ranking_requests"].docs[0]["fragment_ids"] == ["f1"]


def test_rank_returns_scored_candidates(auth_client):
    response = auth_client.post(
        "/api/ranking/rank",
        json=rank_payload(),
        headers={"Authorization": "Bearer fake"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["model_id"] == "rules-v1"
    assert body["fallback_used"] is False
    assert body["candidates"][0]["fragment_id"] == "f1"
    assert body["candidates"][0]["evidence"]


def test_unknown_model_falls_back_to_rules(auth_client):
    response = auth_client.post(
        "/api/ranking/rank",
        json=rank_payload(model_id="missing-model"),
        headers={"Authorization": "Bearer fake"},
    )
    body = response.json()
    assert response.status_code == 200
    assert body["model_id"] == "rules-v1"
    assert body["fallback_used"] is True


def test_model_card_endpoint_lists_adapters(auth_client):
    response = auth_client.get(
        "/api/ranking/model-card", headers={"Authorization": "Bearer fake"}
    )
    assert response.status_code == 200
    assert any(m["id"] == "rules-v1" for m in response.json()["models"])


def test_feedback_persists_server_side_user_id(auth_client):
    payload = {
        "request_id": "req-1",
        "project_id": "p1",
        "fragment_id": "f1",
        "event": "insert",
        "insertion_id": "region-1",
        "rank_position": 1,
        "model_id": "rules-v1",
    }
    response = auth_client.post(
        "/api/ranking/feedback",
        json=payload,
        headers={"Authorization": "Bearer fake"},
    )
    assert response.status_code == 200
    docs = _stub_db["ranking_feedback"].docs
    assert len(docs) == 1
    doc = docs[0]
    assert doc["user_id"] == FAKE_USER_ID
    assert doc["event"] == "insert"
    assert doc.get("insertion_id") == "region-1"
    assert doc["rank_position"] == 1
    assert "created_at" in doc
    # OAuth material must never be stored.
    assert "access_token" not in doc and "authorization" not in {
        k.lower() for k in doc
    }


def test_slow_adapter_triggers_timeout_fallback(auth_client):
    """A ranker that exceeds RANK_TIMEOUT_SECONDS falls back to rules-v1."""
    from ranking.baselines import RulesRanker
    from ranking.registry import RankerRegistry
    from ranking.service import RankingService

    class SlowRanker:
        model_id = "slow-v1"

        def healthy(self):
            return True

        def rank(self, request):
            time.sleep(3)
            raise AssertionError("should have timed out before reaching here")

    reg = RankerRegistry()
    reg.register(RulesRanker())
    reg.register(SlowRanker())
    slow_service = RankingService(reg)

    import api.routes.ranking as ranking_mod

    original_service = ranking_mod._service
    original_timeout = ranking_mod.RANK_TIMEOUT_SECONDS
    ranking_mod._service = slow_service
    ranking_mod.RANK_TIMEOUT_SECONDS = 0.5
    try:
        response = auth_client.post(
            "/api/ranking/rank",
            json=rank_payload(model_id="slow-v1"),
            headers={"Authorization": "Bearer fake"},
        )
        body = response.json()
        assert response.status_code == 200
        assert body["model_id"] == "rules-v1"
        assert body["fallback_used"] is True
    finally:
        ranking_mod._service = original_service
        ranking_mod.RANK_TIMEOUT_SECONDS = original_timeout


def test_rank_logs_exposure(auth_client):
    response = auth_client.post(
        "/api/ranking/rank",
        json=rank_payload(),
        headers={"Authorization": "Bearer fake"},
    )
    assert response.status_code == 200
    body = response.json()
    docs = _stub_db["ranking_requests"].docs
    assert len(docs) == 1
    doc = docs[0]
    assert doc["request_id"] == body["request_id"]
    assert doc["user_id"] == FAKE_USER_ID
    assert doc["project_id"] == "p1"
    assert doc["model_id_requested"] == "rules-v1"
    assert doc["model_id_served"] == body["model_id"]
    assert doc["fallback_used"] is False
    assert doc["fragment_ids"] == [c["fragment_id"] for c in body["candidates"]]
    # rules-v1 exposes no signal vector. The slot is still logged per candidate.
    assert doc["candidate_signals"] == [None] * len(body["candidates"])
    assert doc["n_candidates_in"] == 1
    assert "created_at" in doc
    # Session content and auth material must never be stored.
    lowered = {k.lower() for k in doc}
    assert "text_intent" not in lowered
    assert "access_token" not in lowered
    assert "authorization" not in lowered


def test_beat_fit_revision_survives_exposure_export(auth_client):
    import numpy as np

    from ranking import beat_sync
    from ranking.beat_fit_ranker import BeatFitRanker
    from ranking.research.export import export_request_rows

    times = np.arange(431) * beat_sync.HOP_LENGTH / beat_sync.SAMPLE_RATE
    frames = beat_sync.Frames(
        np.ones((12, len(times)), dtype=np.float32),
        np.asarray(times % 0.5, dtype=np.float32),
        np.ones(len(times), dtype=np.float32), times, 10.0,
    )
    payload = rank_payload(model_id="beat-fit-v1")
    payload["session"]["session_beats"] = beat_sync.session_beats(
        [beat_sync.Placement(frames, 0)], 120,
    )
    payload["candidates"][0]["beat_frames"] = beat_sync.encode_frames(frames)
    body = auth_client.post(
        "/api/ranking/rank", json=payload, headers={"Authorization": "Bearer fake"},
    ).json()
    assert body["model_id"] == "beat-fit-v1"
    row, = export_request_rows(_stub_db["ranking_requests"].docs, "test-salt")
    assert row["implementation_revision"] == BeatFitRanker.model_card["implementation_revision"]


def test_rank_logs_signal_vectors_for_fusion(auth_client):
    import numpy as np

    def unit(seed):
        v = np.random.default_rng(seed).normal(size=1024)
        return (v / np.linalg.norm(v)).tolist()

    ctx = unit(0)
    payload = rank_payload(model_id="fusion-5sig-v1")
    payload["session"]["region_audio_embeddings"] = [ctx]
    payload["session"]["context_tags"] = ["dark"]
    payload["candidates"] = [
        {
            **payload["candidates"][0],
            "fragment_id": fid,
            "audio_embedding": emb,
            "text_embedding": [0.0],
        }
        for fid, emb in (("same", ctx), ("other", unit(1)))
    ]
    response = auth_client.post(
        "/api/ranking/rank", json=payload, headers={"Authorization": "Bearer fake"}
    )
    assert response.status_code == 200
    body = response.json()
    assert body["model_id"] == "fusion-5sig-v1" and body["fallback_used"] is False
    assert body["candidates"][0]["fragment_id"] == "same"
    doc = _stub_db["ranking_requests"].docs[0]
    assert doc["candidate_signals"] == [c["signals"] for c in body["candidates"]]
    assert all(len(sig) == 7 for sig in doc["candidate_signals"])
    assert doc["candidate_signal_names"][-2:] == ["chroma_beat_aligned", "onset_pattern"]
    assert doc["candidate_signals"][0][0] == pytest.approx(1.0)


def test_rank_logs_exposure_on_fallback(auth_client):
    response = auth_client.post(
        "/api/ranking/rank",
        json=rank_payload(model_id="missing-model"),
        headers={"Authorization": "Bearer fake"},
    )
    assert response.status_code == 200
    doc = _stub_db["ranking_requests"].docs[0]
    assert doc["model_id_requested"] == "missing-model"
    assert doc.get("implementation_revision") is None
    assert doc["model_id_served"] == "rules-v1"
    assert doc["fallback_used"] is True


def test_rank_succeeds_when_exposure_logging_fails(auth_client):
    class BrokenCollection:
        def insert_one(self, doc):
            raise RuntimeError("mongo down")

    _stub_db._collections["ranking_requests"] = BrokenCollection()
    response = auth_client.post(
        "/api/ranking/rank",
        json=rank_payload(),
        headers={"Authorization": "Bearer fake"},
    )
    assert response.status_code == 200
    assert response.json()["candidates"]


def test_intent_endpoint_returns_parsed_fields(auth_client):
    from ranking.schemas import ParsedIntent

    parsed = ParsedIntent(tags=["dark", "cinematic"], roles=["bass"], bpm=90)
    with patch("api.routes.ranking.parse_intent", return_value=parsed):
        response = auth_client.post(
            "/api/ranking/intent",
            json={"text": "darker, more cinematic, not too heavy"},
            headers={"Authorization": "Bearer fake"},
        )
    assert response.status_code == 200
    body = response.json()["parsed"]
    assert body["tags"] == ["dark", "cinematic"]
    assert body["roles"] == ["bass"]
    assert body["bpm"] == 90


def test_intent_endpoint_degrades_to_null_on_failure(auth_client):
    with patch("api.routes.ranking.parse_intent", return_value=None):
        response = auth_client.post(
            "/api/ranking/intent",
            json={"text": "something"},
            headers={"Authorization": "Bearer fake"},
        )
    assert response.status_code == 200
    assert response.json()["parsed"] is None


def test_intent_endpoint_requires_auth(anon_client):
    response = anon_client.post("/api/ranking/intent", json={"text": "dark"})
    assert response.status_code in (401, 422)


def test_rank_applies_parsed_intent_without_llm_call(auth_client):
    """parsed_intent tags reach intent_match; no Gemini call on the rank path."""
    payload = rank_payload()
    payload["session"]["text_intent"] = "something moodier"
    payload["session"]["parsed_intent"] = {
        "tags": ["dark", "bass"],
        "roles": [],
        "bpm": None,
        "key": None,
    }
    with patch("ranking.intent._get_genai_client") as get_client:
        response = auth_client.post(
            "/api/ranking/rank",
            json=payload,
            headers={"Authorization": "Bearer fake"},
        )
    assert response.status_code == 200
    get_client.assert_not_called()
    evidence = {
        e["code"]: e["contribution"]
        for e in response.json()["candidates"][0]["evidence"]
    }
    # "something moodier" alone matches no tags; the expansion does.
    assert evidence.get("intent_match", 0) > 0


def test_ready_reports_dependencies(anon_client):
    response = anon_client.get("/ready")
    assert response.status_code == 200
    body = response.json()
    assert body["mongo"] == "ok"
    assert body["clap"] in {"disabled", "loading", "ready"}
    assert "rules-v1" in body["models"]
    assert isinstance(body["fusion_registered"], bool)


class _FakeClap:
    """Stands in for MsClapAdapter: unit vector whose first entry is the RMS."""

    _model = object()

    def encode_audio(self, waveform, sample_rate):
        import numpy as np

        vector = np.zeros(1024)
        vector[0] = float(np.sqrt(np.mean(np.square(waveform)))) + 1e-6
        return vector / np.linalg.norm(vector)


def _wav_bytes(seconds=1.0, freq=220.0, sr=22050, stereo=False):
    import io

    import numpy as np
    import soundfile

    t = np.linspace(0, seconds, int(sr * seconds), endpoint=False)
    mono = (0.3 * np.sin(2 * np.pi * freq * t)).astype("float32")
    data = np.stack([mono, mono], axis=1) if stereo else mono
    buf = io.BytesIO()
    soundfile.write(buf, data, sr, format="WAV")
    return buf.getvalue()


def test_session_embed_returns_embeddings_chroma_and_failures(auth_client, monkeypatch):
    from ranking.adapters import shared

    # No timeout: this checks real DSP output, which includes a cold
    # librosa/Numba import. The partial-response test below covers the
    # production timeout path.
    monkeypatch.setattr("api.routes.ranking.EMBED_TIMEOUT_SECONDS", None)
    monkeypatch.setenv("POCKET_ENABLE_CLAP", "1")
    frames = MagicMock(side_effect=AssertionError("a request without a grid has no beat frames"))
    monkeypatch.setattr("ranking.beat_sync.frames", frames)
    shared.reset_for_tests(_FakeClap())
    response = auth_client.post(
        "/api/ranking/session-embed",
        files=[
            ("files", ("a.wav", _wav_bytes(), "audio/wav")),
            ("files", ("b.wav", _wav_bytes(stereo=True), "audio/wav")),
            ("files", ("bad.wav", b"not audio at all", "audio/wav")),
        ],
        headers={"Authorization": "Bearer fake"},
    )
    assert response.status_code == 200
    body = response.json()
    frames.assert_not_called()
    assert body["total"] == 3 and body["encoded"] == 2
    assert len(body["embeddings"]) == 2 and all(len(e) == 1024 for e in body["embeddings"])
    assert len(body["chroma"]) == 2 and all(len(c) == 12 for c in body["chroma"])
    # A 220 Hz tone is an A, so pitch class 9 dominates the chroma profile.
    assert max(range(12), key=lambda i: body["chroma"][0][i]) == 9
    assert body["failed"] == [{"file": "bad.wav", "reason": body["failed"][0]["reason"]}]
    assert body["timed_out"] is False
    shared.reset_for_tests(None)


def test_session_embed_places_regions_on_the_project_grid(auth_client, monkeypatch):
    import json

    from ranking.adapters import shared

    # No timeout: this checks real DSP output, which includes a cold
    # librosa/Numba import. The partial-response test below covers the
    # production timeout path.
    monkeypatch.setattr("api.routes.ranking.EMBED_TIMEOUT_SECONDS", None)
    monkeypatch.setenv("POCKET_ENABLE_CLAP", "1")
    shared.reset_for_tests(_FakeClap())
    try:
        response = auth_client.post(
            "/api/ranking/session-embed",
            files=[("files", ("a.wav", _wav_bytes(seconds=6.0), "audio/wav"))],
            data={
                "bpm": "120",
                # One region from beat 4 for 4 beats (2 s to 4 s at 120 BPM).
                "placements": json.dumps([[{"start_beats": 4, "duration_beats": 4}]]),
            },
            headers={"Authorization": "Bearer fake"},
        )
        assert response.status_code == 200
        beats = response.json()["session_beats"]
        assert beats["bpm"] == 120.0
        assert len(beats["beat_times"]) == 21 and len(beats["beat_chroma"]) == 20
        assert len(beats["onsets"]) == 20 * 8
        sounding = [any(v > 0 for v in row) for row in beats["beat_chroma"]]
        assert sounding[4:8] == [True] * 4
        assert not any(sounding[:4]) and not any(sounding[8:])

        with patch("api.routes.ranking.clap.get_msclap", return_value=None) as get_model:
            fast = auth_client.post(
                "/api/ranking/session-embed",
                files=[("files", ("a.wav", _wav_bytes(seconds=6.0), "audio/wav"))],
                data={
                    "bpm": "120", "beats_only": "true",
                    "placements": json.dumps([[{"start_beats": 4, "duration_beats": 4}]]),
                },
                headers={"Authorization": "Bearer fake"},
            )
        assert fast.status_code == 200
        get_model.assert_not_called()
        assert fast.json()["session_beats"] == beats
        assert fast.json()["embeddings"] == fast.json()["chroma"] == []
        assert fast.json()["encoded"] == 1

        no_tempo = auth_client.post(
            "/api/ranking/session-embed",
            files=[("files", ("a.wav", _wav_bytes(), "audio/wav"))],
            data={"placements": json.dumps([[{"start_beats": 0, "duration_beats": 4}]])},
            headers={"Authorization": "Bearer fake"},
        )
        assert no_tempo.status_code == 200 and no_tempo.json()["session_beats"] is None

        malformed = auth_client.post(
            "/api/ranking/session-embed",
            files=[("files", ("a.wav", _wav_bytes(), "audio/wav"))],
            data={"bpm": "120", "placements": json.dumps([])},
            headers={"Authorization": "Bearer fake"},
        )
        assert malformed.status_code == 400
    finally:
        shared.reset_for_tests(None)


def test_session_embed_is_503_when_clap_disabled(auth_client, monkeypatch):
    from ranking.adapters import shared

    monkeypatch.delenv("POCKET_ENABLE_CLAP", raising=False)
    shared.reset_for_tests(None)
    response = auth_client.post(
        "/api/ranking/session-embed",
        files=[("files", ("a.wav", _wav_bytes(), "audio/wav"))],
        headers={"Authorization": "Bearer fake"},
    )
    assert response.status_code == 503


def test_feedback_marks_orphan_when_no_exposure(auth_client):
    payload = {
        "request_id": "orphan-req",
        "project_id": "p1",
        "fragment_id": "f1",
        "event": "insert",
        "rank_position": 1,
        "model_id": "rules-v1",
    }
    response = auth_client.post(
        "/api/ranking/feedback",
        json=payload,
        headers={"Authorization": "Bearer fake"},
    )
    assert response.status_code == 200
    doc = _stub_db["ranking_feedback"].docs[0]
    assert doc["exposure_verified"] is False


def test_feedback_marks_verified_when_exposure_exists(auth_client):
    auth_client.post(
        "/api/ranking/rank",
        json=rank_payload(),
        headers={"Authorization": "Bearer fake"},
    )
    request_id = _stub_db["ranking_requests"].docs[0]["request_id"]
    payload = {
        "request_id": request_id,
        "project_id": "p1",
        "fragment_id": "f1",
        "event": "insert",
        "rank_position": 1,
        "model_id": "rules-v1",
    }
    response = auth_client.post(
        "/api/ranking/feedback",
        json=payload,
        headers={"Authorization": "Bearer fake"},
    )
    assert response.status_code == 200
    doc = _stub_db["ranking_feedback"].docs[0]
    assert doc["exposure_verified"] is True


def test_feedback_ignores_user_id_in_body(auth_client):
    payload = {
        "request_id": "req-2",
        "project_id": "p1",
        "fragment_id": "f1",
        "event": "undo",
        "rank_position": 2,
        "model_id": "rules-v1",
        "user_id": "attacker-user",
    }
    response = auth_client.post(
        "/api/ranking/feedback",
        json=payload,
        headers={"Authorization": "Bearer fake"},
    )
    assert response.status_code == 200
    assert _stub_db["ranking_feedback"].docs[0]["user_id"] == FAKE_USER_ID


@pytest.mark.parametrize("bpm", ["nan", "inf", "1000000000", "0", "19.9", "360.1"])
def test_session_embed_rejects_unsupported_tempo_before_encoding(auth_client, bpm):
    response = auth_client.post(
        "/api/ranking/session-embed", data={"bpm": bpm},
        files=[("files", ("clip.wav", b"unused", "audio/wav"))],
        headers={"Authorization": "Bearer fake"},
    )
    assert response.status_code == 422


@pytest.mark.parametrize("value", ['NaN', 'Infinity', '-Infinity'])
def test_region_positions_refuse_nonfinite_values(value):
    from fastapi import HTTPException

    from api.routes.ranking import _parse_placements

    with pytest.raises(HTTPException):
        _parse_placements('[[{"start_beats": ' + value + '}]]', 1)


def test_rank_falls_back_when_the_database_read_fails(auth_client):
    def broken(*args, **kwargs):
        raise RuntimeError("database unavailable")

    with patch("api.routes.ranking.attach_audio_embeddings", broken):
        response = auth_client.post(
            "/api/ranking/rank",
            json=rank_payload(model_id="fusion-5sig-v1"),
            headers={"Authorization": "Bearer fake"},
        )
    assert response.status_code == 200
    body = response.json()
    assert body["model_id"] == "rules-v1"
    assert body["fallback_used"] is True


def test_rank_survives_a_failing_intent_step(auth_client):
    def broken(request):
        raise ValueError("bad parsed intent")

    with patch("api.routes.ranking.apply_parsed_intent", broken):
        response = auth_client.post(
            "/api/ranking/rank", json=rank_payload(), headers={"Authorization": "Bearer fake"}
        )
    assert response.status_code == 200


def test_rank_rejects_too_many_candidates(auth_client):
    payload = rank_payload()
    payload["candidates"] = payload["candidates"] * 201
    response = auth_client.post(
        "/api/ranking/rank", json=payload, headers={"Authorization": "Bearer fake"}
    )
    assert response.status_code == 422


def test_session_embed_timeout_preserves_completed_files(auth_client, monkeypatch):
    import numpy as np

    from api.routes import ranking
    from ranking.adapters import shared

    monkeypatch.setenv("POCKET_ENABLE_CLAP", "1")
    monkeypatch.setattr(ranking, "EMBED_TIMEOUT_SECONDS", 1.0)
    calls = []

    def encode(mono, sample_rate, abandoned, *, need_beats):
        calls.append(len(mono))
        if len(calls) == 2:
            deadline = time.monotonic() + 5
            while not abandoned["value"] and time.monotonic() < deadline:
                time.sleep(0.01)
            return None
        return np.ones(1024), [1.0] * 12, None

    monkeypatch.setattr(ranking, "_encode_region", encode)
    shared.reset_for_tests(_FakeClap())
    try:
        wav = _wav_bytes()
        response = auth_client.post(
            "/api/ranking/session-embed",
            files=[("files", (name, wav, "audio/wav")) for name in ("a.wav", "b.wav")],
            headers={"Authorization": "Bearer fake"},
        )
        assert response.status_code == 200
        body = response.json()
        assert body["timed_out"] and body["encoded"] == 1 and body["total"] == 2
        assert len(calls) == 2
    finally:
        shared.reset_for_tests(None)


def test_session_warmup_never_waits_for_torch(auth_client, monkeypatch):
    from ranking.adapters import shared

    monkeypatch.setenv("POCKET_ENABLE_CLAP", "1")
    monkeypatch.setattr(shared, "warming", True, raising=False)
    with patch.object(shared, "get_msclap", side_effect=AssertionError("blocked on torch")):
        response = auth_client.post(
            "/api/ranking/session-embed", files={"files": ("test.wav", _wav_bytes())},
        )
    assert response.status_code == 503 and response.headers["retry-after"]
    assert auth_client.get("/ready").json()["clap"] == "loading"
    ranked = auth_client.post("/api/ranking/rank", json=rank_payload())
    assert ranked.json()["model_id"] == "rules-v1"


def test_session_queue_counts_against_timeout(auth_client, monkeypatch):
    import asyncio

    from api.routes import ranking

    slots = asyncio.Semaphore(0)
    monkeypatch.setattr(ranking, "_embed_slots", slots)
    monkeypatch.setattr(ranking, "EMBED_TIMEOUT_SECONDS", 0.02)
    with patch.object(slots, "acquire") as acquire:
        async def busy():
            await asyncio.sleep(0.15)
            return True
        acquire.side_effect = busy
        response = auth_client.post(
            "/api/ranking/session-embed", files={"files": ("test.wav", _wav_bytes())},
            data={"beats_only": "true", "bpm": "120", "placements": '[[{"start_beats":0}]]'},
        )
    assert response.json()["timed_out"] and slots.locked()


def test_intent_timeout_covers_quota_and_keeps_explicit_fields(auth_client, monkeypatch):
    import time

    from api.routes import ranking

    monkeypatch.setattr(ranking, "INTENT_TIMEOUT_SECONDS", .03)
    monkeypatch.setattr(ranking, "consume_daily_quota", lambda *_: time.sleep(.12))
    with patch.object(ranking, "parse_intent", return_value=None) as provider:
        response = auth_client.post(
            "/api/ranking/intent", json={"text": "a warm bass at 120 bpm"},
            headers={"Authorization": "Bearer fake"},
        )
    provider.assert_not_called()
    assert response.json()["parsed"]["bpm"] == 120
    assert response.json()["source"] == "explicit"


@pytest.mark.parametrize("text", ["not 120 BPM", "90 or 120 BPM", "不要 130 bpm", "100-120 BPM"])
def test_intent_fallback_never_guesses_ambiguous_bpm(auth_client, text):
    with patch("api.routes.ranking.parse_intent", return_value=None):
        response = auth_client.post(
            "/api/ranking/intent", json={"text": text},
            headers={"Authorization": "Bearer fake"},
        )
    assert response.json()["parsed"] is None
