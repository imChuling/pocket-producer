"""Local scale / membership fixture. Deliberately place one accepted item last."""

import os
import sys
import time
from pathlib import Path

from model_first_flow import fixture
from train_recall import read, sm
from fastapi.testclient import TestClient
from bson import ObjectId
from ranking.cross_role import find_fits
from api.pipeline.fusion_grouping import fusion_weights


def run(folder, extra):
    app, db = fixture("http://127.0.0.1")
    os.environ["POCKET_ENABLE_CLAP"] = "0"
    model = sm.load_model(os.environ["POCKET_SKETCH_WEIGHTS"])
    docs = []
    for split in ("train", "dev", "test", "transfer"):
        for r in read(extra if split == "transfer" else folder, extra, split):
            doc = r["doc"]
            doc["representations"]["audio_semantic"].update(
                input_sha256=r["digest"], revision="fixture"
            )
            doc.update(
                _id=ObjectId(),
                user_id="musician",
                status="ready",
                audio_url="gs://offline/fixture",
                tags=[r["kind"]],
                user_edited_fields=["tags"],
                created_at=len(docs) + 1,
            )
            docs.append(doc)
    # Functional probe, not an accuracy sample. Find a passing pair, then alter chronology only.
    for query in docs[:100]:
        matches = find_fits(
            query, (d for d in docs if d != query), fusion_weights(), sketch=model
        )
        if matches:
            break
    assert matches
    partner = ObjectId(matches[0]["id"])
    peer = next(d for d in docs if d["_id"] == partner)
    peer["created_at"] = 0
    db.fragments.insert_many(docs)
    db.fragments.insert_one(dict(peer, _id=ObjectId(), user_id="foreign"))
    from api.pipeline import library_index
    from ranking import library_match

    library_index._cache.clear()
    library_match._features.clear()
    with TestClient(app) as client:
        url = f"/api/fragments/{query['_id']}/fits"

        def search():
            res = client.get(url + "?search=across")
            assert res.status_code == 200, res.text[:80]
            return res.json()["fits"]

        elapsed = []
        for _ in range(6):
            start = time.perf_counter()
            hits = search()
            elapsed.append(round(1000 * (time.perf_counter() - start)))
            assert hits[0]["id"] == str(partner) and len(hits) <= 12
            assert [h["id"] for h in hits[:3]] == [h["id"] for h in matches]
        print(
            "pool",
            len(docs) - 1,
            "cold+warm ms",
            elapsed,
            "cache",
            len(library_index._cache),
        )
        more = client.get(url + "?search=compare").json()["fits"]
        assert len(more) == 12 and all(not r["can_pair"] for r in more)
        assert (
            client.post(
                url + "/project", json=dict(search="compare", partner_id=str(partner))
            ).status_code
            == 422
        )
        assert db.projects.count_documents({}) == 0
        # Capture the original candidate pool before changing query recordings.
        compact = list(library_index._cache.values())
        assert {d["_id"] for d in compact} == {
            d["_id"] for d in docs if d["_id"] != query["_id"]
        }
        if getattr(model.library, "harmonic", None):
            source = next(d for d in docs if d["tags"] == ["vocal"])
            path = f"/api/fragments/{source['_id']}/fits"
            trials = []
            for _ in range(5):
                start = time.perf_counter()
                result = client.get(path + "?search=harmony").json()
                trials.append(round(1000 * (time.perf_counter() - start)))
                assert result["search"] == "harmony" and len(result["fits"]) == 12
                assert all(
                    len(row["taste"]) == (30 if model.library.harmonic.melody else 26)
                    for row in result["fits"]
                )
            if query["_id"] != source["_id"]:
                assert {d["_id"] for d in library_index._cache.values()} == {
                    d["_id"] for d in docs
                }
            print("vocal harmony warm ms", trials, flush=True)
            row = result["fits"][0]
            # A pitch reset may be a valid alternative. Use a genuinely unoffered edit.
            approved = [
                row["edit"],
                *(row[k]["edit"] for k in ("original", "explore", "timing", "pitch") if k in row),
            ]
            bad_edit = next(
                dict(row["edit"], semitones=s)
                for s in range(-5, 7)
                if dict(row["edit"], semitones=s) not in approved
            )
            assert (
                client.post(
                    path + "/project",
                    json=dict(
                        search="harmony",
                        partner_id=row["id"],
                        edit=bad_edit,
                    ),
                ).status_code
                == 409
            )
            assert db.projects.count_documents({}) == 0
        # Throughput probe only. Replicate compact records with unique ids,
        # excluding Mongo I/O and full verification. Never count as new audio.
        from ranking.cross_role import role

        def expanded():
            for i in range(10000):
                yield dict(compact[i % len(compact)], _id=str(i))

        runs = []
        for _ in range(5):
            start = time.perf_counter()
            candidates, _ = library_match.retrieve(
                model, model.route(query), expanded(), role
            )
            runs.append(round(1000 * (time.perf_counter() - start)))
            assert len(candidates) <= (
                48 if model.library.reference_cuts is not None else 24
            )
        print("10000 replicated descriptors, retrieval only ms", runs)
        body = dict(search="across", partner_id=str(partner))
        db.fragments.update_one({"_id": partner}, {"$set": {"user_id": "elsewhere"}})
        assert all(d["id"] != str(partner) for d in search())
        assert client.post(url + "/project", json=body).status_code == 409
        db.fragments.update_one({"_id": partner}, {"$set": {"user_id": "musician"}})
        assert client.post(url + "/project", json=body).status_code == 200
        assert db.projects.count_documents({}) == 1
        print(
            "PASS: oldest match, repeatability, owner transfer, stale rejection and confirmed project"
        )


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
