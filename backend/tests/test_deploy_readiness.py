import os
import subprocess
from pathlib import Path

import pytest


@pytest.mark.parametrize(("probe_status", "ready"), [(0, True), (22, False)])
def test_deploy_exits_according_to_readiness(tmp_path, probe_status, ready):
    for name, body in {
        "gcloud": """echo '{"status":{"url":"https://unused.invalid",
                    "latestReadyRevisionName":"tested","traffic":[
                    {"revisionName":"tested","percent":100}]}}'""",
        "curl": f"exit {probe_status}",
        "sleep": "exit 0",
    }.items():
        stub = tmp_path / name
        stub.write_text(f"#!/bin/sh\n{body}\n")
        stub.chmod(0o755)

    script = Path(__file__).resolve().parents[1] / "deploy" / "deploy.sh"
    result = subprocess.run(
        ["bash", str(script), "--config"], capture_output=True, text=True,
        env={**os.environ, "PATH": f"{tmp_path}:/usr/bin:/bin"}, check=False,
    )
    assert (result.returncode == 0) is ready, result.stdout + result.stderr


def test_start_does_not_wait_for_optional_mcp(tmp_path):
    for name in ["mongodb-mcp-server", "curl", "sleep", "uvicorn"]:
        stub = tmp_path / name
        stub.write_text(f"#!/bin/sh\necho {name}\nexit 1\n")
        stub.chmod(0o755)
    result = subprocess.run(
        ["bash", str(Path(__file__).resolve().parents[1] / "start.sh")],
        capture_output=True, text=True,
        env={"PATH": f"{tmp_path}:/usr/bin:/bin", "PORT": "8000"}, check=False,
    )
    assert "uvicorn" in result.stdout and "sleep" not in result.stdout


def test_api_import_defers_inference_dependencies():
    import sys

    subprocess.run(
        [sys.executable, "-c", "import api.main, sys; "
         "assert not {'torch', 'google.genai'} & sys.modules.keys()"],
        cwd=Path(__file__).resolve().parents[1], check=True,
    )


def test_candidate_requires_tagged_model_readiness(tmp_path):
    script = Path(__file__).resolve().parents[1] / "deploy" / "deploy.sh"
    for name, body in {
        "gcloud": """
            echo "$@" >> calls
            case "$*" in
              *describe*) echo '{"status":{"latestReadyRevisionName":"tested",
                          "traffic":[{"tag":"cold-check","revisionName":"tested",
                          "url":"https://candidate.invalid"}]}}' ;;
            esac""",
        "curl": """
            echo "$@" >> calls
            if [ -e text ]; then
              echo '{"mongo":"ok","clap":"ready","clap_text":"ready","fusion_registered":true}'
            elif [ -e polled ]; then
              touch text
              echo '{"mongo":"ok","clap":"ready","clap_text":"loading","fusion_registered":true}'
            else
              touch polled
              echo '{"mongo":"ok","clap":"loading","fusion_registered":true}'
            fi""",
        "sleep": "exit 0",
    }.items():
        stub = tmp_path / name
        stub.write_text(f"#!/bin/sh\n{body}\n")
        stub.chmod(0o755)
    result = subprocess.run(
        ["bash", str(script), "--candidate"], cwd=tmp_path, capture_output=True, text=True,
        env={**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}"}, check=False,
    )
    calls = (tmp_path / "calls").read_text()
    assert result.returncode == 0
    assert "--no-traffic" in calls and "--tag" in calls and "status.traffic" in calls
    assert calls.count("https://candidate.invalid/ready") == 3


def test_auth_verification_yields_to_the_event_loop(monkeypatch):
    import asyncio
    import threading

    from api import auth

    loop_thread = threading.get_ident()
    monkeypatch.setattr(auth, "_init_firebase", lambda: None)

    def verify(token):
        assert threading.get_ident() != loop_thread
        return {"uid": "test-user"}

    monkeypatch.setattr(auth.auth, "verify_id_token", verify)
    assert asyncio.run(auth.verify_firebase_token("Bearer test")) == "test-user"


def test_entrypoint_only_reads_baked_weights_when_audio_is_enabled(tmp_path):
    hub = tmp_path / "hub"
    for repo, name in (
        ("microsoft--msclap", "CLAP_weights_2023.pth"), ("gpt2", "model.safetensors"),
    ):
        snapshot = hub / f"models--{repo}/snapshots/id"
        snapshot.mkdir(parents=True)
        (snapshot / name).write_bytes(b"test")
    for name in ("mongodb-mcp-server", "uvicorn", "cat"):
        stub = tmp_path / name
        stub.write_text('#!/bin/sh\necho "$0 $*" >&2\n')
        stub.chmod(0o755)
    for enabled in ("1", "0"):
        result = subprocess.run(
            ["bash", str(Path(__file__).resolve().parents[1] / "start.sh")],
            env={"PATH": f"{tmp_path}:/usr/bin:/bin", "PORT": "8000", "HF_HOME": str(tmp_path),
                 "HF_HUB_OFFLINE": "1", "POCKET_ENABLE_CLAP": enabled},
            capture_output=True, text=True, check=True,
        )
        assert ("CLAP_weights_2023.pth" in result.stderr) == (enabled == "1")
        assert ("model.safetensors" in result.stderr) == (enabled == "1")


def test_deploy_cannot_pass_by_probing_the_old_revision(tmp_path):
    for name, body in {
        "gcloud": """echo '{"status":{"url":"https://old.invalid",
                    "latestReadyRevisionName":"candidate",
                    "traffic":[{"revisionName":"previous","percent":100}]}}'""",
        "curl": "touch probed",
    }.items():
        stub = tmp_path / name
        stub.write_text(f"#!/bin/sh\n{body}\n")
        stub.chmod(0o755)
    script = Path(__file__).resolve().parents[1] / "deploy" / "deploy.sh"
    result = subprocess.run(
        ["bash", str(script)], cwd=tmp_path, capture_output=True, text=True,
        env={**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}"}, check=False,
    )
    assert result.returncode != 0 and not (tmp_path / "probed").exists()


def test_failed_audio_warmup_does_not_claim_ready_and_recovers(monkeypatch):
    from types import SimpleNamespace

    import numpy as np

    from api import main
    from ranking.adapters import shared

    class InlineThread:
        def __init__(self, *, target, **kwargs):
            self.target = target

        def start(self):
            self.target()

    fake = SimpleNamespace(
        _model=object(), encode_text=lambda _: None,
        encode_audio=lambda *_: np.full(1024, np.nan),
    )
    monkeypatch.setenv("POCKET_ENABLE_CLAP", "1")
    monkeypatch.setattr(main, "threading", SimpleNamespace(Thread=InlineThread))
    monkeypatch.setattr(shared, "_adapter", fake)
    monkeypatch.setattr(shared, "warming", False)
    monkeypatch.setattr(shared, "warmup_failed", False)
    main._warm_clap_in_background()
    assert shared.status() == "failed"
    fake.encode_audio = lambda *_: np.ones(1024) / 32
    shared.encode_audio(np.zeros(16000), 16000)
    assert shared.status() == "ready"


def test_first_db_ping_precedes_optional_warmups(monkeypatch):
    import asyncio
    import threading

    from api import _clients, main

    calls = []
    owner = threading.get_ident()

    def ping():
        assert threading.get_ident() != owner
        threading.Event().wait(0.05)
        calls.append("ping")

    monkeypatch.setattr(main, "_ping_mongo", ping)
    monkeypatch.setattr(main, "_warm_clap_in_background", lambda: calls.append("clap"))
    monkeypatch.setattr(_clients, "get_gcs_client", lambda: calls.append("storage"))
    monkeypatch.setattr(main, "get_genai_client", lambda: calls.append("gemini"))

    async def start():
        async with main.lifespan(main.app):
            calls.append("serving")

    asyncio.run(start())
    assert calls[0] == "ping" and "clap" in calls


def test_slow_db_does_not_block_startup_indefinitely(monkeypatch):
    import asyncio
    import threading

    from api import _clients, main

    finished = threading.Event()
    monkeypatch.setattr(main, "DB_STARTUP_SECONDS", 0.02)
    monkeypatch.setattr(main, "_ping_mongo", lambda: finished.wait(2))
    monkeypatch.setattr(main, "_warm_clap_in_background", lambda: None)
    monkeypatch.setattr(_clients, "get_gcs_client", lambda: None)
    monkeypatch.setattr(main, "get_genai_client", lambda: None)

    async def start():
        async with main.lifespan(main.app):
            finished.set()

    asyncio.run(asyncio.wait_for(start(), timeout=1))


def test_audio_warmup_is_available_before_text(monkeypatch):
    from types import SimpleNamespace

    import numpy as np

    from api import main
    from ranking.adapters import shared

    seen = []
    monkeypatch.setattr(shared, "text_state", "loading")
    fake = SimpleNamespace(
        _model=None, graph=object(),
        encode_audio=lambda *_: np.ones(1024) / 32,
        encode_text=lambda _: seen.append(shared.status()),
    )
    monkeypatch.setenv("POCKET_ENABLE_CLAP", "1")
    threads = SimpleNamespace(Thread=lambda **kw: SimpleNamespace(start=kw["target"]))
    monkeypatch.setattr(main, "threading", threads)
    monkeypatch.setattr(shared, "_adapter", fake)
    monkeypatch.setattr(shared, "warming", False)
    monkeypatch.setattr(shared, "warmup_failed", False)
    from api.routes import ranking
    monkeypatch.setattr(ranking._service._registry, "adapters", lambda: [])
    main._warm_clap_in_background()
    assert seen == ["ready"]
    assert shared.status() == "ready"


def test_entrypoint_prefetches_only_graph_when_present(tmp_path):
    snapshot = tmp_path / "hub/models--microsoft--msclap/snapshots/id"
    snapshot.mkdir(parents=True)
    (snapshot / "CLAP_weights_2023.pth").touch()
    graph = tmp_path / "audio.pt"
    graph.write_bytes(b"test")
    for name in ("mongodb-mcp-server", "uvicorn", "cat"):
        stub = tmp_path / name
        stub.write_text('#!/bin/sh\necho "$0 $*" >&2\n')
        stub.chmod(0o755)
    result = subprocess.run(
        ["bash", str(Path(__file__).resolve().parents[1] / "start.sh")],
        env={"PATH": f"{tmp_path}:/usr/bin:/bin", "PORT": "8000", "HF_HOME": str(tmp_path),
             "HF_HUB_OFFLINE": "1", "POCKET_ENABLE_CLAP": "1", "POCKET_CLAP_GRAPH": str(graph)},
        capture_output=True, text=True, check=True,
    )
    assert str(graph) in result.stderr
    assert "CLAP_weights" not in result.stderr


def test_text_fallback_is_independent_and_retried(monkeypatch):
    from types import SimpleNamespace

    from ranking.adapters import shared

    def fail(_):
        raise ValueError("fixture")

    fake = SimpleNamespace(graph=object(), encode_text=fail)
    monkeypatch.setenv("POCKET_ENABLE_CLAP", "1")
    monkeypatch.setattr(shared, "_adapter", fake)
    monkeypatch.setattr(shared, "text_state", "loading")
    assert shared.status() == "ready"
    with pytest.raises(ValueError):
        shared.encode_text(["test"])
    assert shared.text_status() == "failed" and shared.status() == "ready"
    fake.encode_text = lambda _: "works"
    assert shared.encode_text(["test"]) == "works"
    assert shared.text_status() == "ready"
    monkeypatch.setenv("POCKET_ENABLE_CLAP", "0")
    assert shared.text_status() == "disabled"


@pytest.mark.parametrize("url, local", [
    ("https://mcp.example/mcp", False),
    ("http://127.0.0.1:8081/mcp", True),
])
def test_only_start_local_mcp_when_used(tmp_path, url, local):
    for name in ("mongodb-mcp-server", "uvicorn"):
        stub = tmp_path / name
        stub.write_text(f"#!/bin/sh\necho {name}\n")
        stub.chmod(0o755)
    result = subprocess.run(
        ["bash", str(Path(__file__).resolve().parents[1] / "start.sh")],
        env={"PATH": f"{tmp_path}:/usr/bin:/bin", "PORT": "8000", "MCP_SERVER_URL": url},
        capture_output=True, text=True, check=True,
    )
    assert "uvicorn" in result.stdout
    assert ("mongodb-mcp-server" in result.stdout) == local
