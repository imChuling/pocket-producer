"""Isolated live-encoder smoke test. Run in its own process with local CLAP weights."""

import io
import os
import subprocess
import threading
import uuid
from contextlib import contextmanager, nullcontext
from types import SimpleNamespace

import numpy as np
import requests
import soundfile as sf
import uvicorn
from musician_flow import LocalBlob, api_fixture, free_port, wait_until


def fixture(origin):
    os.environ.update(
        POCKET_GROUPING_MODE="model_first",
        POCKET_WARM_FEATURES="1",
        HF_HUB_OFFLINE="1",
        POCKET_ENABLE_CLAP="0",
        AUDIO_SERVICE_URL="",
        GCS_BUCKET="offline",
        CORS_ORIGINS=origin,
    )
    from api.bootstrap import create_app

    app = create_app()
    LocalBlob.exists = lambda *args, **kwargs: False
    actual, db, _ = api_fixture(origin)
    assert actual is app
    # mongomock has no transaction API. Exercise the transaction body once,
    # without claiming to test Atlas retries or isolation.
    db.client.start_session = lambda: nullcontext(
        SimpleNamespace(with_transaction=lambda callback: callback(None))
    )
    os.environ["POCKET_ENABLE_CLAP"] = "1"
    from api import _clients
    from api.routes import ranking
    from ranking.service import default_service

    ranking._service = default_service()

    def blocked(*args, **kwargs):
        raise AssertionError("Cloud inference is disabled")

    _clients.get_genai_client = blocked
    return app, db


def take(lead):
    notes = [60, 64, 67, 62, 65, 69, 62, 60, 64, 67, 65, 62, 60, 57, 59, 60]
    roots = [48, 48, 48, 50, 53, 53, 50, 48, 48, 48, 53, 50, 48, 45, 43, 48]
    durations = [0.65, 0.34, 0.68, 0.64, 0.68, 0.33, 0.65, 0.98] * 2
    sr = 22050
    parts = []
    for i, length in enumerate(durations):
        t = np.arange(round(sr * (length - 0.045))) / sr
        pitches = [notes[i]] if lead else [roots[i] + n for n in (0, 7, 12)]
        y = sum(
            np.sin(2 * np.pi * 440 * 2 ** ((note - 69) / 12) * t) for note in pitches
        )
        y *= (
            np.minimum(1, t / 0.012)
            * np.minimum(1, t[::-1] / 0.04)
            * np.exp(-(1 if lead else 4) * t)
        )
        parts.extend(
            [
                y / max(abs(y)) * (0.35 if i % 4 == 0 else 0.24),
                np.zeros(round(sr * 0.045)),
            ]
        )
    buf = io.BytesIO()
    sf.write(buf, np.concatenate(parts), sr, format="WAV", subtype="PCM_16")
    if not lead:
        return buf.getvalue()
    return subprocess.check_output(
        [
            "ffmpeg",
            "-loglevel",
            "error",
            "-i",
            "-",
            "-c:a",
            "opus",
            "-strict",
            "experimental",
            "-f",
            "webm",
            "-",
        ],
        input=buf.getvalue(),
    )


def prepare(url, db, token):
    from api.pipeline import processing
    from tools import embedding

    def call(method, path, status=200, **kw):
        res = requests.request(
            method,
            url + "/api/" + path,
            timeout=40,
            headers={"Authorization": token},
            **kw,
        )
        assert res.status_code == status, (path, res.status_code, res.text[:160])
        return res.json()

    ids = []
    for lead in (True, False):
        ext = "webm" if lead else "wav"
        key = str(uuid.uuid4())
        payload = take(lead)

        def send(data, status):
            return call(
                "POST",
                "ingest",
                status,
                data={"take_id": key},
                files={"file": ("take." + ext, data, "audio/" + ext)},
            )

        fid = send(payload, 202)["fragment_id"]
        assert send(payload, 202)["fragment_id"] == fid
        send(payload + b"different", 409)
        ids.append(fid)
        print(ext, "replay and conflict verified", flush=True)
    wait_until(
        lambda: (
            db.fragments.count_documents(
                {
                    "status": "ready",
                    "representations.audio_semantic.vector": {"$size": 1024},
                    "representations.beat_frames": {"$exists": True},
                }
            )
            == 2
        ),
        timeout=105,
    )
    assert (
        db.fragments.count_documents({}) == 2 and db.projects.count_documents({}) == 0
    )
    assert (
        not processing.tag_fragment_direct.await_count
        and not embedding.generate_embedding.await_count
    )
    for fid, title, tag in zip(
        ids, ["Test lead line", "Test piano part"], ["lead vocals", "piano chords"]
    ):
        path = "fragments/" + fid
        doc = call("GET", path)
        print("Capture", doc["tags"], doc.get("bpm"), doc.get("key"), flush=True)
        assert doc["model_first"] and "representations" not in doc
        call("POST", path + "/title", data={"title": title})
        call("POST", path + "/tags", json={"tags": [tag]})
    for fid, other in [ids, ids[::-1]]:
        result = call("GET", f"fragments/{fid}/fits")
        assert len(result["fits"]) == 1, result
        match = result["fits"][0]
        assert match["id"] == other and match["complement"] and match["can_pair"]
        if os.environ.get("POCKET_PART_MATCH_WEIGHTS"):
            assert isinstance(match["part_match"], (float, int)), match
            assert not call("GET", f"fragments/{fid}/fits?target=invalid", 422).get(
                "fits"
            )
            assert (
                call("GET", f"fragments/{fid}/fits?target=" + match["role"])["fits"][0][
                    "id"
                ]
                == other
            )
            opposite = "voice" if match["role"] == "backing" else "backing"
            assert not call("GET", f"fragments/{fid}/fits?target=" + opposite)["fits"]
            call(
                "POST",
                f"fragments/{fid}/fits/project",
                409,
                json={"target": opposite, "partner_id": other},
            )
        print(
            "Suggestion",
            match["role"],
            match["rhythm"],
            match["harmony"],
            match["fusion"],
            flush=True,
        )
    assert not db.projects.count_documents({})
    return ids, call


def run():
    port = free_port()
    url = f"http://127.0.0.1:{port}"
    app, db = fixture(url)
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        wait_until(lambda: server.started)
        (left, right), call = prepare(url, db, "Bearer test-only")
        fits = f"fragments/{left}/fits"
        from bson import ObjectId

        peer = {"_id": ObjectId(right)}
        db.fragments.update_one(peer, {"$set": {"user_id": "other"}})
        assert not call("GET", fits)["fits"]
        call("GET", f"fragments/{right}/fits", 404)
        call("POST", fits + "/project", 409, json={"partner_id": right})
        db.fragments.update_one(peer, {"$set": {"user_id": "musician"}})
        call("POST", fits + "/project", 400, json={"partner_id": left})
        body = {"partner_id": right}
        if os.environ.get("POCKET_SKETCH_WEIGHTS"):
            body["search"] = "across"
            assert (
                call("GET", fits + "?search=across")["fits"][0]["sketch_basis"]
                == "pulse_pitch"
            )
            call("GET", fits + "?search=invalid", 422)
            with weak_evidence(db, peer):
                assert call("GET", fits + "?search=across")["reason"] == "uncertain"
                call("POST", fits + "/project", 409, json=body)
                assert db.projects.count_documents({}) == 0
            print("PASS: declined weak evidence and blocked stale confirmation")
        pid = call("POST", fits + "/project", json=body)["project_id"]
        call("POST", fits + "/project", 409, json={"partner_id": right})
        call("POST", "reset-projects", 409)
        call("POST", "reprocess-projects", 409)
        detail = call("GET", "projects/" + pid)
        assert len(detail["fragments"]) == 2 and db.projects.count_documents({}) == 1
        assert not call("GET", fits)["fits"][0]["can_pair"]
        mix = {
            "left": left,
            "right": right,
            "balance": 40,
            "offset_ms": 180,
            "loop": True,
            "revision": 0,
        }
        route = "projects/" + pid + "/mix"
        call("POST", route, 422, json={**mix, "offset_ms": 9999})
        call("POST", route, 422, json={**mix, "semitones": 7})
        call("POST", route, 409, json={**mix, "left": right, "right": left})
        call("POST", route, 409, json={**mix, "left": str(ObjectId())})
        assert call("POST", route, json=mix)["revision"] == 1
        call("POST", route, 409, json=mix)
        assert call("GET", "projects/" + pid)["mix"] == {**mix, "revision": 1}
        print(
            "Saved balance, timing, loop, membership and stale-write protection verified"
        )
        print(
            "Owner isolation, confirmation, duplicate protection and project reads verified"
        )
    finally:
        server.should_exit = True
        thread.join(5)


@contextmanager
def weak_evidence(db, peer):
    # Only change test fixture data. Substitute a different grid for a stale analysis.
    from ranking import beat_sync

    key = "representations.beat_frames"
    previous = db.fragments.find_one(peer)["representations"]["beat_frames"]
    f = beat_sync.decode_frames(previous)
    f.onset[:] = np.arange(len(f.onset)) % 19 == 0
    f.rms[:] = 0.05
    f.chroma[:] = np.roll(f.chroma, 1, axis=0)
    db.fragments.update_one(peer, {"$set": {key: beat_sync.encode_frames(f)}})
    try:
        yield
    finally:
        db.fragments.update_one(peer, {"$set": {key: previous}})


def perform_browser(page, origin, db, bucket, mobile):
    import re

    from api.pipeline import processing
    from playwright.sync_api import expect
    from tools import embedding

    errors = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.add_init_script("""localStorage.setItem("pocket-producer-tour-seen",
        JSON.stringify({dashboard:true, project:true}));""")
    page.goto(origin + "/capture", wait_until="domcontentloaded")
    page.get_by_text(
        "Record, type, upload, or import your first musical idea"
    ).wait_for()

    def button(name):
        return page.get_by_role("button", name=name, exact=True)

    for lead, ext in [(True, "webm"), (False, "wav")]:
        with page.expect_response(lambda r: r.url.endswith("/api/ingest")) as response:
            page.locator('input[type="file"]').set_input_files(
                {
                    "name": "take." + ext,
                    "mimeType": "audio/" + ext,
                    "buffer": take(lead),
                }
            )
        assert response.value.status == 202
    wait_until(
        lambda: (
            db.fragments.count_documents(
                {
                    "status": "ready",
                    "representations.audio_semantic.vector": {"$size": 1024},
                    "representations.beat_frames": {"$exists": True},
                }
            )
            == 2
        ),
        timeout=100,
    )
    expect(button("Find what fits")).to_have_count(2, timeout=35000)
    if os.environ.get("POCKET_SKETCH_WEIGHTS"):
        first = db.fragments.find_one({}, sort=[("created_at", 1)])
        with weak_evidence(db, {"_id": first["_id"]}):
            button("Find what fits").first.click()
            page.get_by_text("No clear fit", exact=False).wait_for(timeout=8000)
            expect(button("Create project")).to_have_count(0)
            button("Explore other parts").click()
            page.get_by_text("Preview up to 10 seconds together", exact=False).first.wait_for()
            button("Hide suggestions").click()
        print("PASS: no fit, manual exploration and restored evidence")
    button("Find what fits").first.click()
    if os.environ.get("POCKET_SKETCH_WEIGHTS"):
        page.get_by_text("Preview up to 10 seconds together", exact=False).first.wait_for(timeout=8000)
    elif os.environ.get("POCKET_PART_MATCH_WEIGHTS"):
        page.get_by_text("Preview up to 10 seconds together", exact=False).first.wait_for()
    button("Play together").click()
    expect(button("Stop pair")).to_be_visible()
    button("Play").first.click()
    expect(button("Play together")).to_be_visible()
    if os.environ.get("POCKET_SKETCH_WEIGHTS"):
        learn = page.get_by_label("Remember my choices on this device")
        learn.check()
        expect(button("Not a fit")).to_have_count(0)
        button("Play together").click()
        button("Not a fit").wait_for(timeout=6000)
        button("Not a fit").click()
        expect(button("Create project")).to_have_count(0)
        button("Hide suggestions").click()
        button("Find what fits").first.click()
        button("Undo rejection").click()
        button("Play together").click()
        button("Works for me").click()
        expect(button("Undo choice")).to_be_visible()
        learn.uncheck()
        expect(button("Undo choice")).to_have_count(0)
        learn.check()
        expect(button("Undo choice")).to_be_visible()
        button("Clear choices").click()
        button("Erase all and turn off").click()
        expect(learn).not_to_be_checked()
        print(
            "PASS: heard-only voting, rejection, reopen, undo, preference, pause, erase"
        )
    assert db.projects.count_documents({}) == 0
    button("Create project").click()
    page.get_by_role("link", name=re.compile("Pair with")).first.click()
    expect(page.get_by_role("slider", name="Part balance")).to_be_visible()
    button("Play together").click()
    expect(button("Stop pair")).to_be_visible()
    for label, position in [
        ("Solo left", "0"),
        ("Solo right", "100"),
        ("Center", "50"),
    ]:
        button(label).click()
        expect(page.get_by_role("slider", name="Part balance")).to_have_value(position)
    button("Stop pair").click()
    timing = page.get_by_role("slider", name="Timing offset")
    timing.press("ArrowRight")
    page.get_by_role("checkbox", name="Loop", exact=True).check()
    page.get_by_role("slider", name="Part balance").press("ArrowRight")
    button("Save mix").click()
    page.get_by_text("Mix saved", exact=True).wait_for()
    page.reload()
    expect(timing).to_have_value("10")
    expect(page.get_by_role("slider", name="Part balance")).to_have_value("51")
    expect(page.get_by_role("checkbox", name="Loop", exact=True)).to_be_checked()
    button("Play together").click()
    expect(button("Stop pair")).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    button("Stop pair").click()
    with page.expect_download() as exported:
        button("Export WAV").click()
    with sf.SoundFile(exported.value.path()) as audio:
        assert audio.channels == 2 and audio.subtype == "PCM_16"
        assert 8 < audio.frames / audio.samplerate <= 10
        assert np.max(np.abs(audio.read())) > 0.02
    print("PASS: persisted timing, balance, loop and non-silent stereo WAV")
    assert db.projects.count_documents({}) == 1
    page.get_by_role("link", name="Try project audio in Audiotool").click()
    button("Rehearsal").click()
    button("Suggest 3").click()
    button("Preview").first.click()
    button("Stop preview").click()
    button("Insert into Audiotool").first.click()
    page.wait_for_function("typeof window.ack === 'function'")
    page.evaluate("window.ack()")
    button("Undo").wait_for()
    page.get_by_role("combobox", name="Ranking model").select_option(
        label="Cross-role fit"
    )
    button("Suggest 3 again").click()
    page.get_by_text("Served by cross-role-v1", exact=False).wait_for()
    button("Undo").click()
    page.get_by_text("Removed", exact=False).first.wait_for()
    assert (
        page.evaluate(
            "window.sessionDocument.queryEntities.ofTypes('audioRegion').get().length"
        )
        == 0
    )
    wait_until(lambda: db.projects.count_documents({}) == 1)
    assert db.projects.find_one()["mix"]["revision"] == 1
    print(
        "PASS: optional offline DAW insert, cross-role session ranking, undo and retained mix"
    )
    assert (
        not processing.tag_fragment_direct.await_count
        and not embedding.generate_embedding.await_count
    )
    assert not errors, errors
    print(
        "PASS: unedited pair from browser uploads, audition, project, solo, balance and replay"
    )


if __name__ == "__main__":
    import sys

    if "--browser" in sys.argv:
        from musician_flow import run as browser_run

        browser_run(lambda origin: (*fixture(origin), None), perform_browser)
    else:
        run()
