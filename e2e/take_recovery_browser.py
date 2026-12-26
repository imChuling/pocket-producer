"""Offline microphone recovery when both IndexedDB and the first upload fail.

Run this file for a failure before navigation. Add --late for a failure after
Capture reopens. The existing musician_flow harness also accepts --mobile.
"""

import sys

from playwright.sync_api import expect

from musician_flow import run


def check(page, origin, db, bucket, mobile):
    page.add_init_script("""
        localStorage.setItem("pocket-producer-tour-seen",
            JSON.stringify({dashboard: true, project: true}));
        Object.defineProperty(window, "indexedDB", {
            get() { throw new DOMException("Storage blocked", "SecurityError"); }
        });
        window.testDocument = crypto.randomUUID();
    """)
    late = "--late" in sys.argv
    uploads = []

    def intercept(route):
        assert route.request.method == "POST"
        uploads.append(route)
        if len(uploads) > 1:
            route.continue_()
        elif not late:
            route.abort("internetdisconnected")

    def button(name):
        return page.get_by_role("button", name=name, exact=True)

    def download():
        with page.expect_download() as event:
            button("Download take").click()
        audio = event.value.path().read_bytes()
        assert audio
        return audio

    page.route("**/api/ingest", intercept)
    page.goto(origin + "/capture")
    document = page.evaluate("window.testDocument")
    button("Start recording").click()
    page.get_by_text("0:03", exact=True).wait_for()
    with page.expect_request("**/api/ingest"):
        button("Stop recording").click()
    before = None if late else download()

    for path in ("projects", "capture"):
        page.locator(f'a[href="/{path}"]:visible').first.click()
        page.wait_for_url(origin + "/" + path)
    assert page.evaluate("window.testDocument") == document
    if late:
        # Wait for the new view to finish local recovery before failing the POST.
        expect(button("Start recording")).to_be_enabled()
        expect(button("Retry save")).to_have_count(0)
        uploads[0].abort("internetdisconnected")

    expect(button("Retry save")).to_be_visible()
    expect(page.get_by_role("alert").filter(has_text="Keep this tab open")).to_be_visible()
    audio = download()
    assert before is None or before == audio
    assert len(uploads) == 1 and db.fragments.count_documents({}) == 0
    button("Retry save").click()
    page.get_by_text("Saved to your library.", exact=False).first.wait_for()
    expect(button("Download take")).to_have_count(0)
    assert len(uploads) == 2
    assert db.fragments.count_documents({}) == db.capture_receipts.count_documents({}) == 1
    assert len(bucket.files) == 1 and next(iter(bucket.files.values())).data == audio
    assert db.fragments.find_one()["upload"]["duration_sec"] > 2.5
    button("Play").click()
    expect(button("Pause")).to_be_visible()
    print(f"PASS same-tab recovery, explicit retry, original bytes and playback ({mobile=}, {late=})")


if __name__ == "__main__":
    run(perform_flow=check)
