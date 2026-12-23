"""Explicit instrument tags, real previews, local auth/database/storage."""

from datetime import datetime, UTC, timedelta
from pathlib import Path
import sys
import os
from bson import ObjectId
from playwright.sync_api import expect
from musician_flow import run
from model_first_flow import fixture
from train_context import read
from sketch_data import ROOT


def setup(origin):
    app, db = fixture(origin)
    os.environ["POCKET_ENABLE_CLAP"] = "0"
    from api._clients import get_gcs_client

    bucket = get_gcs_client()
    fs, extra = map(Path, sys.argv[1:3])
    data = read(fs, extra, "test")
    vocal = [r for r in data if r["kind"] == "vocal"][int("--drift" in sys.argv)]
    selected = [vocal] + [
        r
        for r in data
        if r["kind"] in ("piano", "guitar") and r["user"] != vocal["user"]
    ]
    assert len(selected) > 9
    for i, r in enumerate(selected):
        name = str(r["id"]) + ".mp3"
        with (ROOT / "previews" / name).open("rb") as f:
            bucket.blob(name).upload_from_file(f)
        doc = r["doc"]
        doc["representations"]["audio_semantic"].update(
            input_sha256=r["digest"], revision="fixture"
        )
        doc.update(
            _id=ObjectId(),
            user_id="musician",
            status="ready",
            audio_url="gs://offline/" + name,
            title=r["kind"] + " " + str(i),
            emotions=[],
            themes=[],
            style=[],
            pipeline_step="done",
            tags=[r["kind"]],
            user_edited_fields=["tags"],
            created_at=datetime.now(UTC) - timedelta(minutes=i),
        )
        db.fragments.insert_one(doc)
    return app, db, bucket


def verify(page, origin, db, bucket, mobile):
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.add_init_script(
        """localStorage.setItem("pocket-producer-tour-seen",JSON.stringify({dashboard:true,project:true}))"""
    )
    page.goto(origin + "/capture", wait_until="domcontentloaded")

    def button(name):
        return page.get_by_role("button", name=name, exact=True)

    nav = page.get_by_role("navigation", name="Main", exact=True)
    expect(nav.get_by_role("link", name="Capture")).to_have_attribute(
        "aria-current", "page"
    )
    bell = button("Notifications")
    bell.click()
    expect(bell).to_have_attribute("aria-expanded", "true")
    page.keyboard.press("Escape")
    expect(bell).to_be_focused()
    expect(bell).to_have_attribute("aria-expanded", "false")
    button("Find what fits").first.click()
    with page.expect_response(lambda r: "search=harmony" in r.url) as res:
        button("Try harmony and timing").click()
    items = res.value.json()["fits"]
    assert len(items) >= 3
    piano = "--piano" in sys.argv
    candidates = [
        i for i, d in enumerate(items) if not piano or d["title"].startswith("piano ")
    ]
    i = next(
        (
            j
            for j in candidates
            if items[j]["edit"]["semitones"] or items[j]["edit"]["offset_ms"]
        ),
        candidates[0],
    )
    item = items[i]
    expect(button("Create project")).to_have_count(0)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.get_by_label("Remember my choices on this device").check()
    for _ in range(i // 3):
        button("Show more").click()
    choice = page.get_by_role("combobox", name="Arrangement")
    expect(choice).to_have_value("original")
    expect(choice.locator("option")).to_have_count(2)
    expect(page.get_by_label("Follow phrase timing")).to_have_count(0)
    play = button("Play version").nth(i)
    play.click()
    expect(button("Stop pair")).to_be_visible()
    button("Stop pair").click()
    play.click()
    button("Works for me").click(timeout=10000)
    button("Undo choice").click()
    choice.select_option("suggested")
    expect(button("Create project")).to_have_count(0)
    play.click()
    button("Not a fit").click(timeout=10000)
    button("Undo rejection").click()
    if mobile:
        choice.select_option("original")
        expect(button("Create project")).to_have_count(0)
        play.click()
        item = dict(item, **item["original"])
    with page.expect_response(
        lambda r: "/fits/project" in r.url and r.request.method == "POST"
    ) as confirmation:
        button("Create project").click(timeout=10000)
    assert confirmation.value.ok, confirmation.value.text()
    saved = db.projects.find_one()["mix"]
    assert all(saved[k] == v for k, v in item["edit"].items())
    assert not any(saved.get("drift_ms", [])) or not saved["follow_drift"]
    page.get_by_role("link", name="Pair with " + item["title"]).first.click(
        timeout=10000
    )
    pitch = page.get_by_role("slider", name="Right part pitch")
    timing = page.get_by_role("slider", name="Timing offset")
    expect(pitch).to_have_value(str(item["edit"]["semitones"]))
    expect(timing).to_have_value(str(item["edit"]["offset_ms"]))
    button("Play together").first.click()
    expect(button("Stop pair")).to_be_visible()
    with page.expect_download() as out:
        button("Export WAV").click()
    import soundfile as sf
    import numpy as np

    y, sr = sf.read(out.value.path())
    assert y.shape[1] == 2 and len(y) > 5 * sr and np.std(y) > 0.0001
    if "--pitch" in sys.argv or "--timing" in sys.argv:
        slider, value = (pitch, "2") if "--pitch" in sys.argv else (timing, "320")
        if slider.input_value() == value:
            value = "0"
        slider.fill(value)
        button("Save mix").click()
        page.get_by_text("Mix saved").wait_for()
        page.reload()
        expect(slider).to_have_value(value)
        # Cue views are computed from the decoded recordings on first playback.
        button("Play together").first.click()
        button("Stop pair").click()
        item["edit"]["semitones"] = int(pitch.input_value())
    if "pitch" in items[i]:
        page.get_by_text("Line up two cues", exact=True).click()
        left_cue = page.get_by_role("slider", name="Left cue")
        right_cue = page.get_by_role("slider", name="Right cue")
        left_cue.fill("1750")
        right_cue.fill("100")
        expect(button("Align cues")).to_be_disabled()
        right_cue.fill("1200")
        button("Right cue later").click()
        button("Align cues · +540 ms").click()
        expect(timing).to_have_value("540")
        expect(pitch).to_have_value(str(item["edit"]["semitones"]))
        expect(page.get_by_text("Unsaved changes", exact=True)).to_be_visible()
        button("Save mix").click()
        page.get_by_text("Mix saved").wait_for()
        button("Reset timing").click()
        button("Solo left").click()
        expect(timing).to_have_value("0")
        button("Revert changes").click()
        expect(timing).to_have_value("540")
        expect(page.get_by_label("Part balance")).to_have_value("50")
        expect(button("Revert changes")).to_have_count(0)
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        expect(nav.get_by_role("link", name="Projects")).to_have_attribute(
            "aria-current", "page"
        )
        if output := os.environ.get("POCKET_QA_IMAGES"):
            name = "mobile" if mobile else "desktop"
            page.get_by_role("region", name="Saved pair").screenshot(
                path=Path(output) / f"mix-{name}.png"
            )
        page.reload()
        expect(timing).to_have_value("540")
        print(
            "PASS: cue alignment, range refusal, pitch preservation and persisted timing",
            mobile,
        )
    button("Reset pitch").click()
    button("Reset timing").click()
    button("Save mix").click()
    page.get_by_text("Mix saved").wait_for()
    page.reload()
    expect(pitch).to_have_value("0")
    expect(timing).to_have_value("0")
    assert db.projects.count_documents({}) == 1
    if mobile:
        for width in (320, 390, 768, 1280):
            page.set_viewport_size({"width": width, "height": 844})
            bell.click()
            panel = page.get_by_text("No notifications yet", exact=True)
            expect(panel).to_be_visible()
            box = panel.bounding_box()
            assert box["x"] >= 0 and box["x"] + box["width"] <= width + 1
            page.keyboard.press("Escape")
        page.set_viewport_size({"width": 390, "height": 844})
        page.get_by_role("link", name="Library", exact=True).first.click()
        page.wait_for_url("**/capture#library")
        button("Find what fits").first.wait_for()
        page.wait_for_load_state("networkidle")
        if output := os.environ.get("POCKET_QA_IMAGES"):
            page.screenshot(path=Path(output) / "return-library.png")
        assert 54 <= page.locator("#library").bounding_box()["y"] < 500
        print("PASS: notification bounds at four widths and Library return")
    assert not errors, errors
    print(
        "PASS: vocal, original vs edited preview, votes and undo, approved mix, WAV, reset and reload",
        mobile,
    )


if __name__ == "__main__":
    run(setup, verify)
