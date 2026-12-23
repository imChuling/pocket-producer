"""One process-wide MS-CLAP adapter.

In the service image a frozen audio graph can run independently of the
text encoder. Serialize calls to each encoder. When the graph is
absent the original combined model shares a single lock for both modalities.
"""

import logging
import os
import threading
from pathlib import Path

from ranking.adapters.msclap import MsClapAdapter

_adapter: MsClapAdapter | None = None
_lock = threading.Lock()
infer_lock = threading.Lock()
_text_lock = threading.Lock()
logger = logging.getLogger(__name__)
# Managed by the lifespan warmup. Never take the model lock from /ready.
warming = False
warmup_failed = False
text_state = "loading"


def enabled() -> bool:
    return os.environ.get("POCKET_ENABLE_CLAP") == "1"


def get_msclap() -> MsClapAdapter | None:
    """Return the shared adapter, or None when CLAP is disabled.

    Called from the warmup thread or encoding workers, never from /ready.
    """
    global _adapter
    if _adapter is not None:
        return _adapter
    if not enabled():
        return None
    with _lock:
        if _adapter is None:
            import torch

            from tools.analysis_startup import gate

            torch.set_num_threads(1 if os.getenv("POCKET_TORCH_THREADS") == "1" else 2)
            gate.imported()
            graph = os.getenv("POCKET_CLAP_GRAPH")
            if graph:
                from ranking.adapters.audio_graph import load_audio_graph

                try:
                    text = os.getenv("POCKET_CLAP_TEXT_GRAPH")
                    _adapter = load_audio_graph(Path(graph), Path(text) if text else None)
                    logger.info("Loaded baked MS-CLAP audio graph")
                except Exception:
                    logger.exception("Failed to load audio graph, using original MS-CLAP")
            if _adapter is None:
                _adapter = MsClapAdapter()
    return _adapter


def status() -> str:
    if not enabled():
        return "disabled"
    if warming:
        return "loading"
    if warmup_failed:
        return "failed"
    adapter = _adapter
    if getattr(adapter, "graph", None) is None and getattr(adapter, "_model", None) is None:
        return "loading"
    return "ready"


def encode_audio(waveform, sample_rate: int):
    adapter = get_msclap()
    if adapter is None:
        raise RuntimeError("CLAP is disabled on this server")
    with infer_lock:
        global warmup_failed
        vector = adapter.encode_audio(waveform, sample_rate)
        warmup_failed = False
        return vector


def text_status() -> str:
    return text_state if enabled() else "disabled"


def encode_text(texts: list[str]):
    global text_state
    adapter = get_msclap()
    if adapter is None:
        raise RuntimeError("CLAP is disabled on this server")
    lock = _text_lock if getattr(adapter, "graph", None) is not None else infer_lock
    with lock:
        try:
            result = adapter.encode_text(texts)
        except Exception:
            text_state = "failed"
            raise
        text_state = "ready"
        return result


def reset_for_tests(adapter: MsClapAdapter | None) -> None:
    global _adapter, text_state
    _adapter = adapter
    text_state = "loading"
