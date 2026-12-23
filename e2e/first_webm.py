"""Measure first WebM validation in a fresh process per trial. Local files only."""
import argparse
import asyncio
import io
import json
import math
import os
import statistics
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def trial(path, delay):
    sys.path.insert(0, str(ROOT / "backend"))
    from api.pipeline import validation

    raw = path.read_bytes()
    thread = threading.Thread(target=validation.warm_decoder)
    thread.start()
    try:
        time.sleep(delay)
        start = time.perf_counter()
        info = validation.inspect_upload_sync(io.BytesIO(raw), "take.webm", "audio/webm")
        elapsed = time.perf_counter() - start
        print(json.dumps({**info, "ms": elapsed * 1000}))
    finally:
        thread.join()
        if hasattr(validation, "close_decoder"):
            validation.close_decoder()


async def startup_trial(path, handshake_ms):
    """Real lifespan and codec. Replace remote clients with a fixed local wait."""
    sys.path.insert(0, str(ROOT / "backend"))
    os.environ["POCKET_WARM_FEATURES"] = "1"
    raw = path.read_bytes()
    start = time.perf_counter()
    from api.bootstrap import create_app

    app = create_app()
    from api import _clients, main
    from api.pipeline import validation

    main._ping_mongo = lambda: time.sleep(handshake_ms / 1000)
    _clients.get_gcs_client = lambda: None
    os.environ.pop("GCS_BUCKET", None)
    main.get_genai_client = lambda: None
    main._warm_clap_in_background = lambda: None
    async with main.lifespan(app):
        ready = time.perf_counter()
        info = await asyncio.to_thread(
            validation.inspect_upload_sync, io.BytesIO(raw), "take.webm", "audio/webm",
        )
        end = time.perf_counter()
        print(json.dumps({**info, "ms": (end - ready) * 1000,
                          "startup_and_validation_ms": (end - start) * 1000}))


def measure(path, count, handshake_ms):
    for delay in ((0, .25) if handshake_ms is None else (0,)):
        results = []
        for _ in range(count):
            cmd = [sys.executable, __file__, str(path), "--trial", str(delay)]
            if handshake_ms is not None:
                cmd.extend(["--handshake-ms", str(handshake_ms)])
            results.append(json.loads(subprocess.check_output(cmd)))
        assert len({(r["size_bytes"], r["duration_sec"]) for r in results}) == 1
        for key in ("ms", "startup_and_validation_ms"):
            if key in results[0]:
                times = sorted(r[key] for r in results)
                print(f"{key} delay {delay}s, n={count}, median {statistics.median(times):.2f}, "
                      f"p95 {times[math.ceil(.95*count)-1]:.2f}, max {max(times):.2f}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("recording", type=Path)
    parser.add_argument("--count", type=int, default=6)
    parser.add_argument("--trial", type=float, help=argparse.SUPPRESS)
    parser.add_argument("--handshake-ms", type=int, help="Simulate Mongo latency during startup")
    args = parser.parse_args()
    if args.handshake_ms is not None and args.handshake_ms < 0:
        parser.error("handshake must be nonnegative")
    if args.trial is None:
        if args.count < 1:
            parser.error("count must be positive")
        measure(args.recording, args.count, args.handshake_ms)
    elif args.handshake_ms is not None:
        asyncio.run(startup_trial(args.recording, args.handshake_ms))
    else:
        trial(args.recording, args.trial)
