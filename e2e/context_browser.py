"""Production browser and local API with a seeded, paginated library of real previews."""

from datetime import datetime, UTC, timedelta
from pathlib import Path
import os
import sys
from bson import ObjectId
from musician_flow import run
from model_first_flow import fixture
from train_context import read, sm
from sketch_data import ROOT
from ranking.cross_role import find_fits
from api.pipeline.fusion_grouping import fusion_weights
from playwright.sync_api import expect


def setup(origin):
    app, db = fixture(origin)
    os.environ["POCKET_ENABLE_CLAP"] = "0"
    from api._clients import get_gcs_client

    bucket = get_gcs_client()
    model = sm.load_model(os.environ["POCKET_SKETCH_WEIGHTS"])
    folder, extra = map(Path, sys.argv[1:3])
    docs = []
    now = datetime.now(UTC)
    for i, r in enumerate(read(folder, extra, "test")[:128]):
        doc = r["doc"]
        filename = str(r["id"]) + ".mp3"
        with (ROOT / "previews" / filename).open("rb") as stream:
            bucket.blob(filename).upload_from_file(stream)
        doc["representations"]["audio_semantic"].update(
            input_sha256=r["digest"], revision="fixture"
        )
        doc.update(
            _id=ObjectId(),
            user_id="musician",
            status="ready",
            audio_url="gs://offline/" + filename,
            title="Recording " + str(i),
            emotions=[],
            themes=[],
            style=[],
            pipeline_step="done",
            tags=[r["kind"]],
            user_edited_fields=["tags"],
            created_at=now - timedelta(minutes=i),
        )
        docs.append(doc)
    for query in docs:
        hits = find_fits(query, docs, fusion_weights(), sketch=model, personal=True)
        if hits:
            break
    assert hits
    query["created_at"] = now
    peer = next(d for d in docs if str(d["_id"]) == hits[0]["id"])
    peer["created_at"] = now - timedelta(days=366)
    bucket.oldest = str(peer["_id"])
    bucket.title = peer["title"]
    db.fragments.insert_many(docs)
    return app, db, bucket


def verify(page, origin, db, bucket, mobile):
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.add_init_script("""localStorage.setItem("pocket-producer-tour-seen",
        JSON.stringify({dashboard:true, project:true}));""")
    page.goto(origin + "/capture", wait_until="domcontentloaded")

    def button(name):
        return page.get_by_role("button", name=name, exact=True)

    with page.expect_response(lambda r: "/fits?search=across" in r.url) as res:
        button("Find what fits").first.click()
    assert res.value.json()["fits"][0]["id"] == bucket.oldest
    button("Compare more recordings").click()
    page.get_by_text("Listening only", exact=False).wait_for()
    expect(button("Create project")).to_have_count(0)
    expect(button("Play together")).to_have_count(3)
    button("Show more").click()
    expect(button("Play together")).to_have_count(6)
    page.get_by_label("Remember my choices on this device").check()
    button("Play together").first.click()
    button("Works for me").first.click(timeout=9000)
    button("Play together").nth(1).click()
    button("Not a fit").first.click(timeout=9000)
    expect(page.get_by_text("2 choices", exact=False)).to_be_visible()
    button("Undo rejection").click()
    button("Undo choice").click()
    assert db.projects.count_documents({}) == 0
    button("Hide suggestions").click()
    button("Find what fits").first.click()
    button("Create project").first.click()
    page.get_by_role("link", name="Pair with " + bucket.title).first.click(timeout=9000)
    expect(page.get_by_role("slider", name="Part balance")).to_be_visible()
    button("Play together").click()
    expect(button("Stop pair")).to_be_visible()
    assert db.projects.count_documents({}) == 1
    assert bucket.oldest in db.projects.find_one()["fragment_ids"]
    assert not errors, errors
    print(
        "PASS: oldest of 127, full-library listening, six comparisons, two votes, undo and project"
    )


if __name__ == "__main__":
    run(setup, verify)
