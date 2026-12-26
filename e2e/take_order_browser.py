"""Offline Capture regressions with a synthetic mic and held upload requests.

Default: two failed recordings. Use --confirm to release a successful save
after navigation, or --restored to do so on retry after IndexedDB recovers.
Each case accepts --mobile. No audio fixtures or downloads are retained.
"""

import sys

from playwright.sync_api import expect

from musician_flow import run


def check(page, origin, db, bucket, mobile):
    confirm = "--confirm" in sys.argv
    restored = "--restored" in sys.argv
    page.add_init_script("""
        localStorage.setItem("pocket-producer-tour-seen",
            JSON.stringify({dashboard: true, project: true}));
        const realStore = window.indexedDB;
        window.blockWrites = false;
        Object.defineProperty(window, "indexedDB", {
            get() {
                if (window.blockWrites) throw new DOMException("Blocked", "SecurityError");
                return realStore;
            }
        });
        window.testDocument = crypto.randomUUID();
    """)
    uploads = []

    def intercept(route):
        assert route.request.method == "POST"
        uploads.append(route)
        # Hold the first save (or the first retry in the restored case).
        if len(uploads) != (2 if restored else 1):
            route.abort("internetdisconnected")

    def button(name):
        return page.get_by_role("button", name=name, exact=True)

    def record(timer):
        button("Start recording").click()
        page.get_by_text(timer, exact=True).wait_for()
        with page.expect_request("**/api/ingest"):
            button("Stop recording").click()

    def reopen():
        for path in ("projects", "capture"):
            page.locator(f'a[href="/{path}"]:visible').first.click()
            page.wait_for_url(origin + "/" + path)
        expect(button("Start recording")).to_be_visible()
        assert page.evaluate("window.testDocument") == document

    def download():
        with page.expect_download() as event:
            button("Download take").click()
        audio = event.value.path().read_bytes()
        assert audio
        return audio

    page.route("**/api/ingest", intercept)
    page.goto(origin + "/capture")
    document = page.evaluate("window.testDocument")
    if not confirm:
        page.evaluate("window.blockWrites = true")
    record("0:02")

    if confirm or restored:
        before = None
        if restored:
            before = download()
            page.evaluate("window.blockWrites = false")
            with page.expect_request("**/api/ingest"):
                button("Retry save").click()
        reopen()
        expect(button("Start recording")).to_be_enabled()
        expect(button("Retry save")).to_have_count(0)
        uploads[-1].continue_()
        page.get_by_text("Saved to your library.", exact=False).first.wait_for()
        expect(button("Retry save")).to_have_count(0)
        expect(button("Discard")).to_have_count(0)
        expect(button("Play")).to_be_visible()
        reopen()
        expect(button("Start recording")).to_be_enabled()
        expect(button("Download take")).to_have_count(0)
        assert len(uploads) == (2 if restored else 1)
        assert db.fragments.count_documents({}) == db.capture_receipts.count_documents({}) == 1
        assert len(bucket.files) == 1
        if restored:
            assert next(iter(bucket.files.values())).data == before
        print(f"PASS late confirmation received once, no stale draft ({mobile=}, {restored=})")
        return

    # B fails first. A fails late. Retrying B must not change the selection.
    reopen()
    record("0:04")
    second = download()
    with page.expect_event("requestfailed", predicate=lambda req: req.url.endswith("/api/ingest")):
        uploads[0].abort("internetdisconnected")
    with page.expect_request("**/api/ingest"):
        button("Retry save").click()
    expect(button("Retry save")).to_be_enabled()
    assert download() == second
    reopen()
    assert download() == second
    page.once("dialog", lambda dialog: dialog.dismiss())
    button("Discard").click()
    assert download() == second
    page.once("dialog", lambda dialog: dialog.accept())
    button("Discard").click()
    first = download()
    assert len(first) < len(second)
    reopen()
    assert download() == first
    assert len(uploads) == 3
    assert db.fragments.count_documents({}) == db.capture_receipts.count_documents({}) == 0
    assert not bucket.files
    print(f"PASS B stays selected until explicit discard, A survives navigation ({mobile=})")


if __name__ == "__main__":
    run(perform_flow=check)
