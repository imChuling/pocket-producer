"""Local-only integration checks with real clips and the private listening packet."""

import io
import json
import os
import sys
import uuid
import zipfile
from pathlib import Path

import soundfile as sf
from fastapi.testclient import TestClient
from model_first_flow import fixture, wait_until
from sketch_listen import source_audio, RATE
from playwright.sync_api import sync_playwright


def browser(folder):
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome", headless=True)
        try:
            for width in [1280, 390]:
                page = browser.new_page(
                    viewport={"width": width, "height": 844}, offline=True
                )
                errors = []
                page.on("pageerror", lambda e: errors.append(str(e)))
                page.goto((folder / "index.html").resolve().as_uri())
                assert page.evaluate("document.body.scrollWidth <= innerWidth")
                wait_until(
                    lambda: page.evaluate(
                        "Array.from(document.querySelectorAll('audio')).every(a=>a.duration>=5)"
                    ),
                    8,
                )
                assert page.get_by_text("都不合适", exact=True).is_disabled()
                for i in [0, 1]:
                    page.locator("audio").nth(i).evaluate("(a)=>a.play()")
                    wait_until(
                        lambda: (
                            page.locator("audio")
                            .nth(i)
                            .evaluate("(a)=>a.currentTime>1.2")
                        ),
                        8,
                    )
                page.get_by_text("都不合适", exact=True).click()
                page.locator("#next").click()
                page.locator("#prev").click()
                page.reload()
                assert (
                    page.get_by_text("都不合适", exact=True).get_attribute(
                        "aria-pressed"
                    )
                    == "true"
                )
                with page.expect_download() as pending:
                    page.locator("#save").click()
                answer = json.loads(pending.value.path().read_text())
                assert answer == dict(
                    code=json.loads((folder / "key.json").read_text())["code"],
                    votes={"1": "neither"},
                )
                assert not errors
                print(
                    "PASS: offline listening, saved choice, reload and anonymous export",
                    width,
                )
                page.context.close()
        finally:
            browser.close()


def real(archive):
    assert os.environ["HF_HUB_OFFLINE"] == "1" and os.environ["POCKET_SKETCH_WEIGHTS"]
    app, db = fixture("http://127.0.0.1:9000")
    with TestClient(app, headers={"Authorization": "Bearer test-only"}) as client:

        def get(path):
            r = client.get("/api/fragments/" + path)
            assert r.status_code == 200, r.text[:150]
            return r.json()

        ids = {}
        with zipfile.ZipFile(archive) as z:
            paths = sorted(
                p
                for p in z.namelist()
                if p.startswith("test/") and p.endswith("/vocals.wav")
            )
            # Named smoke fixtures from the listening packet, never a benchmark.
            for kind, idx in [
                ("vocal", 18),
                ("drums", 28),
                ("piano", 371969),
                ("guitar", 404330),
            ]:
                y = source_audio(
                    z,
                    paths,
                    dict(id=idx, kind=kind, user="musdb/" if idx < 50 else "fs"),
                )
                buf = io.BytesIO()
                sf.write(buf, y, RATE, format="WAV", subtype="PCM_16")
                r = client.post(
                    "/api/ingest",
                    data={"take_id": str(uuid.uuid4())},
                    files={"file": ("take.wav", buf.getvalue(), "audio/wav")},
                )
                assert r.status_code == 202, r.text[:150]
                ids[kind] = r.json()["fragment_id"]
        wait_until(
            lambda: (
                db.fragments.count_documents(
                    {
                        "status": "ready",
                        "representations.audio_semantic.vector": {"$size": 1024},
                    }
                )
                == 4
            ),
            timeout=120,
        )
        for kind, idx in ids.items():
            assert get(idx)["sketch_enabled"]
            records = get(idx + "/fits?search=across")["fits"]
            print("Auto", kind, len(records), flush=True)
            assert all("sketch_basis" in r and r["id"] != idx for r in records)
        for kind, idx in ids.items():
            assert (
                client.post(
                    "/api/fragments/" + idx + "/tags", json={"tags": [kind]}
                ).status_code
                == 200
            )
        assert db.projects.count_documents({}) == 0
        src = ids["vocal"] + "/fits"
        result = get(src + "?search=across&target=backing")
        assert ids["guitar"] in [r["id"] for r in result["fits"]], result
        created = client.post(
            "/api/fragments/" + src + "/project",
            json={"search": "across", "target": "backing", "partner_id": ids["guitar"]},
        )
        assert created.status_code == 200, created.text[:100]
        assert db.projects.count_documents({}) == 1
        print(
            "PASS: 4 real inputs, filtered vocal / acoustic guitar audition and confirmed project"
        )


if __name__ == "__main__":
    browser(Path(sys.argv[1]))
    real(Path(sys.argv[2]))
