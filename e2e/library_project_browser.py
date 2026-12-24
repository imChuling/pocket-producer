"""Exercise hybrid ingestion through project export, with scripted external decisions."""

import io
import os
from unittest.mock import AsyncMock

import numpy as np
import soundfile as sf
from bson import ObjectId
from playwright.sync_api import expect

from model_first_flow import fixture
from musician_flow import run, wait_until

ENTRANCES = np.array([0.12, 0.64, 1.42, 2.02, 2.98, 3.38, 4.17, 4.87, 5.76])


def recording(i):
    sr = 22050
    data = np.zeros(sr * 7)
    t = np.arange(round(sr * 0.22)) / sr
    for j, start in enumerate(ENTRANCES):
        n = round(sr * start)
        data[n : n + len(t)] = (
            0.42 * np.sin(2 * np.pi * (220 + 44 * i + 11 * j) * t) * np.hanning(len(t))
        )
    buf = io.BytesIO()
    sf.write(buf, data, sr, format="WAV")
    return buf.getvalue()


def setup(origin):
    app, db = fixture(origin)
    os.environ.update(
        POCKET_GROUPING_MODE="hybrid",
        POCKET_ENABLE_CLAP="1",
        POCKET_COMPACT_GROUPING="1",
    )
    import agents
    from agents import producer
    from api import _clients
    from api.pipeline import processing
    from api.routes import admin, fragments
    from tools import embedding

    storage = _clients.get_gcs_client()
    storage.decisions = []

    async def decide(db, user, fid, **kw):
        assert user == "musician" and kw.get("compact")
        storage.decisions.append(fid)
        if db.fragments.count_documents({}) == 2:
            return {
                "decision": "new_project",
                "match_id": str(db.fragments.find_one({"type": "text"})["_id"]),
            }
        if db.fragments.count_documents({}) in (3, 4):
            return {
                "decision": "join_project",
                "project_id": str(db.projects.find_one()["_id"]),
            }
        return {"decision": "no_group"}

    agents.group_fragment_with_agents = decide
    producer.generate_project_title = AsyncMock(return_value={"title": "Evening take"})
    producer.generate_next_action = AsyncMock(return_value={})
    producer.refresh_project_score = AsyncMock(return_value={})
    embedding.generate_embedding = AsyncMock(return_value=[0.1, 0.2])
    processing.tag_fragment_direct = AsyncMock(
        return_value={"tags": ["gentle"], "themes": [], "style": [], "emotions": []}
    )
    admin.debounced_dna_update = AsyncMock()
    fragments.debounced_dna_update = AsyncMock()
    return app, db, storage


def verify(page, origin, db, bucket, mobile):
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.add_init_script(
        'localStorage.setItem("pocket-producer-tour-seen",JSON.stringify({dashboard:true,project:true}))'
    )

    def button(name):
        return page.get_by_role("button", name=name, exact=True)

    with page.expect_response(
        lambda r: "/api/fragments" in r.url and r.request.method == "GET"
    ) as res:
        page.goto(origin + "/capture")
    api = res.value.url.split("/api/")[0]
    assert api.startswith("http://127.0.0.1:")
    ids = []
    for i in range(5):
        payload = (
            {
                "file": {
                    "name": f"take{i}.wav",
                    "mimeType": "audio/wav",
                    "buffer": recording(i),
                }
            }
            if i
            else {"text": "Words on a winter evening"}
        )
        response = page.request.post(
            api + "/api/ingest",
            multipart=payload,
            headers={"Authorization": "Bearer test-only"},
        )
        assert response.ok, response.text()
        fid = response.json()["fragment_id"]
        ids.append(fid)
        wait_until(
            lambda: db.fragments.find_one(
                {"_id": ObjectId(fid), "status": "ready", "pipeline_step": "done"}
            )
        )
    assert db.fragments.count_documents({"embedding": {"$exists": True}}) == 5
    wait_until(
        lambda: (
            db.fragments.count_documents(
                {
                    "audio_features": {"$exists": True},
                    "representations.beat_frames": {"$exists": True},
                    "representations.audio_semantic.vector": {"$size": 1024},
                }
            )
            == 4
        ),
        timeout=100,
    )
    assert bucket.decisions == ids[1:], bucket.decisions
    doc = db.projects.find_one()
    assert set(doc["fragment_ids"]) == set(ids[:4]), doc
    page.goto(origin + "/projects")
    expect(button("Reset projects")).to_have_count(0)
    with page.expect_response(
        lambda r: "/reprocess-projects" in r.url and r.request.method == "POST"
    ) as scan:
        button("Check ungrouped fragments").click()
    assert scan.value.json()["processed"] == 1 and bucket.decisions == ids[1:] + [
        ids[-1]
    ]
    page.get_by_text("Evening take", exact=True).first.click()
    right = page.get_by_label("Second recording")
    expect(right.locator("option")).to_have_count(2)
    assert ids[0] not in right.locator("option").evaluate_all(
        "els=>els.map(el=>el.value)"
    )
    right.select_option(index=1)
    selected = right.input_value()
    timing = page.get_by_role("slider", name="Timing offset")
    button("Play together").first.click()
    button("Stop pair").click()
    timing.fill("340")
    expect(right).to_be_disabled()
    button("Solo right").click()
    button("Save mix").click()
    page.get_by_text("Mix saved").wait_for()
    page.reload()
    expect(right).to_have_value(selected)
    expect(timing).to_have_value("340")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    with page.expect_download() as output:
        button("Export WAV").click()
    audio, rate = sf.read(output.value.path())
    assert audio.shape[1] == 2
    hits = np.where(abs(audio[:, 0]) > 0.06)[0]
    starts = hits[np.r_[True, np.diff(hits) > rate * 0.1]] / rate
    np.testing.assert_allclose(starts, ENTRANCES + 0.34 + 0.03, atol=0.01)
    np.testing.assert_allclose(np.diff(starts), np.diff(ENTRANCES), atol=0.003)
    assert (
        db.projects.count_documents({}) == 1
        and db.projects.find_one()["fragment_ids"] == doc["fragment_ids"]
    )
    assert not db.fragments.find_one({"_id": ObjectId(ids[-1])}).get("project_id")
    # The startup probe creates a handle without uploading a file.
    def stored_audio():
        return {key: blob.data for key, blob in bucket.files.items() if hasattr(blob, "data")}

    original_audio = stored_audio()
    recordings = {
        str(f["_id"]): f["audio_url"].removeprefix("gs://offline/")
        for f in db.fragments.find({"type": "audio"})
    }
    assert len(original_audio) == 4 and set(original_audio) == set(recordings.values())
    # Try cancellation, removal with an unaffected mix, then explicit dissolution.
    saved = db.projects.find_one()["mix"]
    remove = button("Remove from project")
    expect(remove).to_have_count(4)
    warnings = []

    def respond(dialog):
        warnings.append(dialog.message)
        if len(warnings) == 1:
            dialog.dismiss()
        else:
            dialog.accept()

    page.on("dialog", respond)
    remove.first.click()
    expect(remove.first).to_be_enabled()
    assert len(warnings) == 1 and len(db.projects.find_one()["fragment_ids"]) == 4
    assert "cannot add" in warnings[0] and "back to this project" in warnings[0]
    for count in [4, 3]:
        members = db.projects.find_one()["fragment_ids"]
        index = next(i for i, fid in enumerate(members) if fid not in (saved["left"], saved["right"]))
        remove.nth(index).click()
        expect(remove).to_have_count(count - 1)
        assert "mix will be lost" not in warnings[-1]
        assert db.projects.find_one()["mix"] == saved
        expect(timing).to_have_value("340")

    page.reload()
    expect(remove).to_have_count(2)
    # Playwright's visibility check alone accepts a fully transparent button.
    delete = button("Delete fragment").first
    delete.scroll_into_view_if_needed()
    expect(delete.locator("..")).to_have_css("opacity", "1")
    expect(delete).to_have_css("opacity", "1")
    deletes = []
    page.on("request", lambda r: deletes.append(r.url) if r.url.endswith("/delete") else None)
    page.remove_listener("dialog", respond)

    def cancel_delete(dialog):
        warnings.append(dialog.message)
        dialog.dismiss()

    page.once("dialog", cancel_delete)
    activate_delete = delete.tap if mobile else delete.click
    activate_delete()
    assert "Permanently delete" in warnings[-1] and "cannot be undone" in warnings[-1]
    page.on("dialog", respond)
    expect(remove).to_have_count(2)
    assert not deletes and db.fragments.count_documents({}) == 5
    assert stored_audio() == original_audio
    assert db.projects.find_one()["mix"] == saved
    button("Add note").first.click()
    page.get_by_placeholder("Add context for the AI", exact=False).first.fill("Keep the timing")
    with page.expect_response(lambda r: r.url.endswith("/notes") and r.request.method == "POST") as note:
        button("Save").first.click()
    assert note.value.ok
    page.reload()
    expect(button("Keep the timing").first).to_be_visible()
    expect(timing).to_have_value("340")
    remove.first.click()
    page.wait_for_url(origin + "/projects")
    assert "dissolve" in warnings[-1] and "mix will be lost" in warnings[-1]
    assert db.projects.count_documents({}) == 0
    assert db.fragments.count_documents({"project_id": {"$exists": False}}) == 5
    assert db.fragments.count_documents({"notes": "Keep the timing"}) == 1
    assert stored_audio() == original_audio
    # Explicitly confirm deletion on a Library card using the isolated fixture.
    page.goto(origin + "/capture#library")
    expect(button("Delete fragment")).to_have_count(5)
    with page.expect_response(lambda r: r.url.endswith("/delete") and r.request.method == "POST") as deleted:
        activate_delete()
    assert "Permanently delete" in warnings[-1] and deleted.value.ok
    expect(button("Delete fragment")).to_have_count(4)
    assert len(deletes) == 1 and db.fragments.count_documents({}) == 4
    deleted_id = deletes[0].split("/")[-2]
    assert not db.fragments.find_one({"_id": ObjectId(deleted_id)})
    assert stored_audio() == {k: data for k, data in original_audio.items() if k != recordings[deleted_id]}
    assert not errors, errors
    print(
        "PASS: five fragments, hybrid create/join/abstain, rescan, three audio choices and lyric, WAV intervals within 3ms, protected note, cancel and remove, visible delete, cancel and confirm",
        mobile,
    )


if __name__ == "__main__":
    run(setup, verify)
