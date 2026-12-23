"""Time one visit to a potentially idle service. Never send account data."""

import argparse
import json
import time
from datetime import UTC, datetime
from urllib.parse import urlsplit

import requests


def probe(origin: str, deadline: float = 210) -> bool:
    target = urlsplit(origin)
    if target.scheme not in {"https", "http"} or not target.hostname or target.username \
            or target.query or target.fragment or target.path not in ("", "/"):
        raise ValueError("Provide a service origin without credentials, path or query")
    started = time.monotonic()
    first_db = first_audio = None
    print("Start UTC", datetime.now(UTC).isoformat(), flush=True)
    with requests.Session() as client:
        while (remaining := deadline - (time.monotonic() - started)) > 0:
            tick = time.monotonic()
            data = {}
            try:
                response = client.get(
                    origin.rstrip("/") + "/ready", headers={"Cache-Control": "no-store"},
                    timeout=min(remaining, 45), allow_redirects=False,
                )
                status = response.status_code
                if status in {200, 503}:
                    body = response.json()
                    if isinstance(body, dict):
                        data = body
            except (requests.RequestException, ValueError) as error:
                status = type(error).__name__
            end = time.monotonic()
            mongo = status == 200 and data.get("mongo") == "ok"
            audio = data.get("clap")
            text = data.get("clap_text")
            fusion = data.get("fusion_registered") is True
            print(json.dumps({
                "elapsed_s": round(end - started, 3), "request_s": round(end - tick, 3),
                "http": status, "mongo_ok": mongo, "clap": audio,
                "clap_text": text, "fusion_registered": fusion,
            }), flush=True)
            if mongo:
                if first_db is None:
                    first_db = end - started
                if audio == "ready" and fusion:
                    if first_audio is None:
                        first_audio = end - started
                    # Earlier revisions had no independent text status.
                    if text in (None, "ready"):
                        detail = f", text {end - started:.3f}s" if text else ""
                        print(f"First observed DB {first_db:.3f}s, audio {first_audio:.3f}s{detail}")
                        return True
                    if text in ("disabled", "failed"):
                        return False
                if audio in ("disabled", "failed") or not fusion:
                    return False
            if isinstance(status, int) and 300 <= status < 500:
                return False
            time.sleep(min(5, max(0, deadline - (end - started))))
    return False


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("origin")
    args = parser.parse_args()
    raise SystemExit(0 if probe(args.origin) else 1)
