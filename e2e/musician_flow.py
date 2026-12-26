"""Run with the backend interpreter plus playwright, mongomock and installed Chrome.

The isolated Next.js copy has no live login or cloud credentials. Real MediaRecorder,
librosa, FastAPI, Rules and the Nexus offline WASM document run on loopback.
Use --interrupt-take to leave Capture mid-recording and recover after reload.
"""
import asyncio
import io
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import wave
from pathlib import Path
from unittest.mock import AsyncMock

import mongomock
import numpy as np
import uvicorn
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
FRONT = ROOT / "frontend"
sys.path.insert(0, str(ROOT / "backend"))


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def wait_until(condition, timeout=30):
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            raise TimeoutError("Local integration check timed out")
        time.sleep(.1)


class LocalBlob:
    def __init__(self, files, key):
        self.files = files
        self.key = key

    def delete(self):
        del self.files[self.key]

    def upload_from_file(self, stream, **_):
        self.data = stream.read()
        self.size = len(self.data)

    def reload(self):
        pass

    def open(self, mode):
        return io.BytesIO(self.data)

    def download_to_filename(self, path):
        Path(path).write_bytes(self.data)


class LocalBucket:
    def __init__(self):
        self.files = {}

    def bucket(self, name):
        return self

    def blob(self, key):
        return self.files.setdefault(key, LocalBlob(self.files, key))


def api_fixture(origin):
    os.environ.update(CORS_ORIGINS=origin, GCS_BUCKET="offline", POCKET_ENABLE_CLAP="0",
                      AUDIO_SERVICE_URL="")
    from api import _clients, deps, main
    from api.pipeline import processing
    from tools import embedding

    deps._mongo = mongomock.MongoClient()
    storage = LocalBucket()
    _clients.get_gcs_client = lambda: storage
    main.app.dependency_overrides[main.verify_firebase_token] = lambda: "musician"
    main.get_genai_client = lambda: None
    main.debounced_dna_update = AsyncMock()
    processing.tag_fragment_direct = AsyncMock(return_value=None)
    embedding.generate_embedding = AsyncMock(return_value=[])
    return main.app, deps.get_db(), storage


def stage(tmp):
    shutil.copytree(FRONT / "src", tmp / "src")
    shutil.copytree(FRONT / "public", tmp / "public")
    for name in ("tsconfig.json", "package.json", "next.config.ts", "postcss.config.mjs"):
        shutil.copy(FRONT / name, tmp / name)
    (tmp / "node_modules").symlink_to(FRONT / "node_modules", target_is_directory=True)
    for name in ("wasm_exec.js", "document_validator.wasm"):
        shutil.copy(FRONT / "node_modules/@audiotool/nexus/dist" / name, tmp / "public" / name)
    (tmp / "src/lib/firebase.ts").write_text("""
import type { User } from "firebase/auth";
export type { User };
export const auth = { currentUser: { uid: "musician", displayName: "Test" } as User };
export const onAuthStateChanged = (_: unknown, cb: (u: User) => void, _error: (error: Error) => void) => {
  cb(auth.currentUser);
  return () => {};
};
export const getIdToken = async () => "test-only";
export const signInWithGoogle = async () => {};
export const signOut = async () => {};
""")
    client = tmp / "src/lib/audiotool/client.ts"
    source = client.read_text()
    client.write_text(source[:source.index("export function createRedirectAuthorize(")]
                      + (ROOT / "e2e/offline-session.ts").read_text())
    layout = tmp / "src/app/layout.tsx"
    source = layout.read_text()
    layout.write_text(source[:source.index("import { Cormorant")] +
                      source[source.index('import "./globals.css"'):source.index("const cormorant")] +
                      'const cormorant = { variable: "" }, inter = cormorant, ibmPlexMono = inter;\n'
                      + source[source.index("export const metadata"):])
    # A repeating note with attacks, never the computer's microphone.
    t = np.arange(48000 * 6) / 48000
    y = .45 * np.sin(2 * np.pi * 220 * t) * np.exp(-4 * (t % .5))
    with wave.open(str(tmp / "tone.wav"), "wb") as wav:
        wav.setparams((1, 2, 48000, 0, "NONE", "NONE"))
        wav.writeframes((32767 * y).astype("<i2").tobytes())


def perform(page, origin, db, bucket, mobile):
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("response", lambda r: print("HTTP", r.status, r.url) if r.status >= 400 else None)
    page.add_init_script("""localStorage.setItem("pocket-producer-tour-seen",
        JSON.stringify({dashboard:true, project:true}));""")
    if "--slow-read" in sys.argv:
        page.add_init_script("""
          const originalFetch = window.fetch.bind(window);
          window.listStarts = [];
          window.fetch = (url, options) => {
            const target = new URL(url instanceof Request ? url.url : url, location.href);
            if (target.pathname === "/api/fragments") window.listStarts.push(performance.now());
            return originalFetch(url, options);
          };
        """)
    page.goto(origin + "/capture", wait_until="domcontentloaded", timeout=90000)
    if "--slow-read" in sys.argv:
        page.get_by_text("Record, type, upload, or import your first musical idea").wait_for(timeout=7500)
        reads = bucket.fragment_reads
        assert len(reads) == 2 and reads[0][0] is None and reads[1][0] == "1"
        starts = page.evaluate("window.listStarts")
        print("List retry seconds (browser, server)", (starts[1]-starts[0])/1000, reads[1][1]-reads[0][1])
        assert 1.7 < (starts[1]-starts[0])/1000 < 7.5
        assert 1.7 < reads[1][1] - reads[0][1] < 7.5
        print("Slow list bypassed in", round(time.monotonic() - reads[0][1], 2), "s")
    print("Capture", page.locator("body").inner_text()[:400])
    def button(name):
        return page.get_by_role("button", name=name, exact=True)

    interrupted = "--interrupt-take" in sys.argv
    if interrupted:
        uploads = []

        def count_upload(request):
            if request.method == "POST" and request.url.endswith("/api/ingest"):
                uploads.append(request.url)

        page.on("request", count_upload)
    elif mobile:
        page.route("**/api/ingest", lambda route: route.abort("internetdisconnected"), times=1)
    elif "--lost-receipt" in sys.argv:
        def lose_ack(route):
            assert route.fetch().status == 202
            route.abort("connectionreset")

        page.route("**/api/ingest", lose_ack, times=1)
    button("Start recording").click()
    expect(button("Stop recording")).to_be_visible()
    page.get_by_text("0:03", exact=True).wait_for()
    if interrupted:
        page.locator('a[href="/projects"]:visible').first.click()
        page.wait_for_url(origin + "/projects")
        page.locator('a[href="/capture"]:visible').first.click()
        page.wait_for_url(origin + "/capture")
    else:
        button("Stop recording").click()
    if mobile or interrupted:
        button("Download take").wait_for()
        assert db.fragments.count_documents({}) == 0
        page.reload(wait_until="domcontentloaded")
        button("Download take").wait_for()
        assert db.fragments.count_documents({}) == 0
        if interrupted:
            with page.expect_download() as download:
                button("Download take").click()
            assert download.value.path().stat().st_size > 0
            assert not uploads
        button("Retry save").click()
    page.get_by_text("Saved to your library.", exact=False).first.wait_for(timeout=60000)
    assert db.fragments.count_documents({}) == db.capture_receipts.count_documents({}) == 1
    assert len(bucket.files) == 1
    if interrupted:
        page.reload(wait_until="domcontentloaded")
        expect(button("Start recording")).to_be_enabled()
        expect(button("Download take")).to_have_count(0)
        assert len(uploads) == 1
    button("Play").wait_for(timeout=60000)
    button("Play").click()
    expect(button("Pause")).to_be_visible()
    button("Pause").click()
    slider = page.get_by_role("slider")
    expect(slider).to_be_enabled()
    if mobile:
        slider.tap()
    else:
        slider.press("Home")
        slider.press("ArrowRight")
    assert float(slider.input_value()) > 0
    expect(button("Play")).to_be_visible()
    wait_until(lambda: db.fragments.find_one({"status": "ready"}))
    saved = db.fragments.find_one()
    assert 2.5 < saved["upload"]["duration_sec"] < 10 and saved.get("audio_features")
    print("Recorded, analyzed and replayed", saved["upload"])
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    assert db.fragments.count_documents({}) == 1
    page.get_by_role("link", name="Try in Audiotool").click()
    button("Rehearsal").click()
    button("Suggest 3").click()
    button("Preview").click()
    button("Stop preview").click()
    expected = ["preview"]
    if mobile:
        button("Skip").click()
        button("Include skipped fragments").click()
        button("Preview").click()
        button("Stop preview").click()
        expected.extend(["reject", "preview"])
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    assert db.ranking_requests.find_one()["model_id_served"] == "rules-v1"
    assert db.ranking_requests.find_one()["fragment_ids"] == [str(saved["_id"])]
    print("Ranked selected recording, preview started and stopped")
    insert = button("Insert into Audiotool")
    regions = "window.sessionDocument.queryEntities.ofTypes('audioRegion').get()"
    page.evaluate("window.ack = null")
    insert.click()
    page.wait_for_function("typeof window.ack === 'function'")
    assert page.evaluate(regions + ".length") == 0
    assert page.evaluate("window.uploadBytes") == next(iter(bucket.files.values())).size
    if mobile:
        page.evaluate("window.ack(new Error('Offline upload refused'))")
        page.get_by_text("Offline upload refused").wait_for()
        assert page.evaluate(regions + ".length") == 0
        assert db.projects.count_documents({}) == 0
        expected.append("accept")
        page.evaluate("window.ack = null")
        insert.click()
        page.wait_for_function("typeof window.ack === 'function'")
    page.evaluate("window.ack()")
    project_link = page.get_by_role("link", name="View project")
    project_link.wait_for()
    if not mobile:
        with page.expect_popup() as popup:
            project_link.click()
        project = popup.value
        project.get_by_role("link", name="Resume linked session").wait_for()
        project.get_by_role("link", name="Try project audio in Audiotool").wait_for()
        project.close()
    assert page.evaluate(regions + ".length") == 1
    assert db.projects.find_one()["fragment_ids"] == [str(saved["_id"])]
    copy = page.evaluate("""async () => {
        const d = window.sessionDocument;
        const region = d.queryEntities.ofTypes('audioRegion').get()[0];
        const c = await d.modify(t => t.clone(region, { region: { positionTicks: 30720 }}));
        return c.id;
    }""")
    print("Upload acknowledged, inserted, mirrored, then duplicated in Nexus")
    button("Undo").click()
    page.get_by_text("Removed", exact=False).first.wait_for()
    assert page.evaluate(regions + ".map(r => r.id)") == [copy]
    assert page.evaluate(regions + "[0].fields.region.fields.positionTicks.value") == 30720
    expected.extend(["accept", "insert", "undo"])
    wait_until(lambda: db.ranking_feedback.count_documents({}) >= len(expected))
    events = list(db.ranking_feedback.find())
    assert [e["event"] for e in events] == expected
    assert all(e["exposure_verified"] for e in events)
    assert events[-1]["insertion_id"] == events[-2]["insertion_id"]
    wait_until(lambda: not db.projects.find_one({"fragment_ids": str(saved["_id"])}))
    assert not errors, errors
    print("PASS: undo preserved copy, mirror cleared, all feedback verified")


def run(setup=api_fixture, perform_flow=perform):
    next_port, api_port = free_port(), free_port()
    origin = f"http://127.0.0.1:{next_port}"
    api_url = f"http://127.0.0.1:{api_port}"
    app, db, bucket = setup(origin)
    if "--slow-read" in sys.argv:
        bucket.fragment_reads = []

        @app.middleware("http")
        async def stall_one_list_read(request, call_next):
            if request.method == "GET" and request.url.path == "/api/fragments":
                bucket.fragment_reads.append((request.query_params.get("_retry"), time.monotonic()))
                if len(bucket.fragment_reads) == 1:
                    await asyncio.sleep(12)
            return await call_next(request)

    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=api_port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    wait_until(lambda: server.started)
    with tempfile.TemporaryDirectory(prefix="pp-flow-") as directory:
        tmp = Path(directory)
        stage(tmp)
        env = dict(os.environ, NEXT_TELEMETRY_DISABLED="1", NEXT_PUBLIC_API_URL=api_url)
        # A fresh dev route compilation can hot-reload the original editor
        # when a project opens in a second tab. Test the built app instead.
        subprocess.run(["node", "node_modules/next/dist/bin/next", "build", "--webpack"],
                       cwd=tmp, env=env, check=True)
        with subprocess.Popen(["node", "node_modules/next/dist/bin/next", "start",
                               "-H", "127.0.0.1", "-p", str(next_port)], cwd=tmp, env=env) as web:
            try:
                def ready():
                    with socket.socket() as sock:
                        return sock.connect_ex(("127.0.0.1", next_port)) == 0
                wait_until(ready)
                with sync_playwright() as playwright:
                    browser = playwright.chromium.launch(channel="chrome", headless=True, args=[
                        "--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream",
                        "--use-file-for-fake-audio-capture=" + str(tmp / "tone.wav"),
                    ])
                    mobile = "--mobile" in sys.argv
                    page = browser.new_page(
                        service_workers="block", is_mobile=mobile, has_touch=mobile,
                        viewport={"width": 390, "height": 844} if mobile else {"width": 1280, "height": 900},
                    )
                    page.route("**/*", lambda route: route.continue_()
                               if route.request.url.startswith((origin + "/", api_url + "/", "blob:"))
                               else route.abort())
                    try:
                        perform_flow(page, origin, db, bucket, mobile)
                    except Exception:
                        print("Last screen", page.locator("body").inner_text()[:1200])
                        raise
                    finally:
                        browser.close()
            finally:
                web.terminate()
                server.should_exit = True
                thread.join(timeout=5)


if __name__ == "__main__":
    run()
