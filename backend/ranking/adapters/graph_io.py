"""Keep cold image reads out of TorchScript deserialization on Cloud Run."""
import logging
import os
import shutil
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path

logger = logging.getLogger(__name__)


def load_graph(loader, path: Path, extra: dict):
    # Only for the trusted, baked towers. Cloud Run /tmp is memory-backed.
    # Stage one tower at a time and release it before the first inference.
    start = time.monotonic()
    source = str(path)
    with ExitStack() as stack:
        if os.getenv("POCKET_STAGE_GRAPHS") == "1":
            try:
                copy = stack.enter_context(tempfile.NamedTemporaryFile())
                with path.open("rb") as stream:
                    shutil.copyfileobj(stream, copy, length=2**21)
                copy.flush()
                source = copy.name
            except OSError:
                logger.warning("Graph staging unavailable, loading baked file directly")
        staged = time.monotonic()
        graph = loader(source, map_location="cpu", _extra_files=extra)
    logger.info("Graph %s stage=%.3fs load=%.3fs",
                path.name, staged - start, time.monotonic() - staged)
    return graph
