"""Offline checks for automatic grouping and non-destructive project listening."""

import asyncio
from unittest.mock import AsyncMock

import pytest
from bson import ObjectId
from fastapi import HTTPException

mongomock = pytest.importorskip("mongomock")
from api.routes import projects, admin  # noqa: E402
from api.pipeline import grouping  # noqa: E402


@pytest.fixture
def library(monkeypatch):
    monkeypatch.setenv("POCKET_GROUPING_MODE", "hybrid")
    db = mongomock.MongoClient().library
    for module in (projects, admin):
        monkeypatch.setattr(module, "get_db", lambda: db)
    monkeypatch.setattr(admin, "debounced_dna_update", AsyncMock())
    return db


def add(db, kind="audio", **values):
    d = dict(user_id="me", status="ready", type=kind, embedding=[1.0])
    if kind == "audio":
        d["audio_url"] = "gs://offline/recording"
    return str(db.fragments.insert_one({**d, **values}).inserted_id)


def test_existing_project_can_mix_two_members_without_replacing_lyrics(library):
    db = library
    a, b, c, words = add(db), add(db), add(db), add(db, "text")
    pid = db.projects.insert_one(
        dict(user_id="me", fragment_ids=[words, a, b, c])
    ).inserted_id

    def save(x, y, rev, **changes):
        body = projects.MixSettings(
            left=x,
            right=y,
            balance=35,
            offset_ms=-325,
            loop=False,
            revision=rev,
            **changes,
        )
        return asyncio.run(projects.save_mix.__wrapped__(None, str(pid), body, "me"))

    assert save(a, b, 0)["revision"] == 1
    for x, y, rev in [(a, c, 0), (a, a, 1), (a, words, 1), (a, add(db), 1)]:
        with pytest.raises(HTTPException):
            save(x, y, rev)
    with pytest.raises(HTTPException):
        save(a, b, 1, drift_ms=[10, 10, 20, 20, 10])
    assert save(c, a, 1)["revision"] == 2
    db.projects.update_one({"_id": pid}, {"$pull": {"fragment_ids": c}})
    with pytest.raises(HTTPException):
        save(c, a, 2)
    assert db.projects.find_one()["fragment_ids"] == [words, a, b]
    db.projects.update_one({"_id": pid}, {"$set": {"audiotool_project_id": "outside"}})
    with pytest.raises(HTTPException):
        save(a, b, 2)


def test_scan_rechecks_all_eligible_kinds_and_skips_new_members(library, monkeypatch):
    from api import pipeline

    first, partner, lyric = add(library), add(library), add(library, "text")
    add(library, embedding=[])
    add(library, user_id="other")
    add(library, status="processing")
    add(library, grouping_pending=True)
    add(library, project_id="existing")
    visited = []

    async def group(db, user, fid, emb, start, skip_if_grouped=False):
        assert skip_if_grouped
        visited.append(fid)
        if fid == first:
            db.fragments.update_many(
                {"_id": {"$in": [ObjectId(first), ObjectId(partner)]}},
                {"$set": {"project_id": "created"}},
            )

    monkeypatch.setattr(pipeline, "memory_and_project", group)
    result = asyncio.run(admin.reprocess_projects.__wrapped__(None, "me"))
    assert visited == [first, lyric]
    assert result["processed"] == 2 and result["unavailable"] == 1


def test_producer_match_id_is_respected_without_deleting_other_projects(
    library, monkeypatch
):
    import agents
    from agents import producer

    monkeypatch.setenv("POCKET_GROUPING_MODE", "llm")
    a, b = add(library), add(library, "text")
    keep = [
        str(
            library.projects.insert_one(
                {"user_id": "me", "fragment_ids": []}
            ).inserted_id
        )
        for _ in range(2)
    ]
    create = AsyncMock(return_value={"project_id": None})
    monkeypatch.setattr(producer, "create_project_from_fragments", create)
    monkeypatch.setattr(
        producer, "generate_project_title", AsyncMock(return_value={"title": "Demo"})
    )

    async def try_group(result):
        monkeypatch.setattr(
            agents, "group_fragment_with_agents", AsyncMock(return_value=result)
        )
        await grouping._group_after_detach(library, "me", a, 0, None)

    asyncio.run(try_group({"decision": "new_project", "match_id": b}))
    assert create.await_args.kwargs["fragment_ids"] == [a, b]
    asyncio.run(
        try_group(
            {
                "decision": "bridge_projects",
                "analysis": [{"project_id": p} for p in keep],
            }
        )
    )
    assert library.projects.count_documents({}) == 2
    assert create.await_count == 1


def test_hybrid_sketch_auditions_do_not_switch_off_grouping(library, monkeypatch):
    from api.routes import fragments
    from tools.model_mode import model_first

    monkeypatch.setattr(fragments, "get_db", lambda: library)
    monkeypatch.setenv("POCKET_SKETCH_WEIGHTS", "local-checkpoint")
    fid = add(library)
    doc = asyncio.run(fragments.get_fragment.__wrapped__(None, fid, "me"))
    assert (
        doc.get("sketch_enabled") and not doc.get("model_first") and not model_first()
    )
    monkeypatch.delenv("POCKET_SKETCH_WEIGHTS")
    doc = asyncio.run(fragments.get_fragment.__wrapped__(None, fid, "me"))
    assert not doc.get("sketch_enabled")


def test_recheck_walks_multiple_pages_and_recovers_abandoned_grouping(
    library, monkeypatch
):
    from datetime import UTC, datetime, timedelta
    from api import pipeline

    pending = add(library, grouping_pending=True, created_at=datetime.now(UTC))
    expired = add(
        library,
        grouping_pending=True,
        analysis_started_at=datetime.now(UTC) - timedelta(hours=1),
    )
    expected = [expired, *(add(library) for _ in range(101))]
    group = AsyncMock()
    monkeypatch.setattr(pipeline, "memory_and_project", group)
    result = asyncio.run(admin.reprocess_projects.__wrapped__(None, "me"))
    assert [call.args[2] for call in group.await_args_list] == expected
    assert pending not in expected and result["processed"] == 102


def test_note_keeps_project_visible_and_preserves_a_concurrent_mix_edit(library, monkeypatch):
    import agents
    from api.pipeline import fusion_grouping
    from api.routes import fragments

    db = library
    pid = ObjectId()
    a, b = [add(db, project_id=str(pid)) for _ in range(2)]
    db.projects.insert_one(dict(_id=pid, user_id="me", fragment_ids=[b, a], title="Duet",
                                completed_actions=["Track piano"]))
    monkeypatch.setattr(fragments, "get_db", lambda: db)
    monkeypatch.setattr(fragments, "debounced_dna_update", AsyncMock())
    monkeypatch.setattr(fusion_grouping, "prepare_hybrid", AsyncMock(return_value=None))
    seen = []

    async def save(revision):
        body = projects.MixSettings(left=b, right=a, balance=36, loop=False,
                                    offset_ms=100 * revision, revision=revision)
        return await projects.save_mix.__wrapped__(None, str(pid), body, "me")

    async def agent(*args):
        seen.append(db.projects.find_one({"_id": pid}))
        await save(1)
        return {"decision": "no_group"}

    async def edit():
        await save(0)
        body = fragments.NotesUpdateRequest(notes="Keep the guitar quiet")
        await fragments.update_fragment_notes.__wrapped__(None, a, body, "me")
        await asyncio.gather(*list(fragments._background_tasks))

    monkeypatch.setattr(agents, "group_fragment_with_agents", agent)
    asyncio.run(edit())
    assert len(seen) == 1 and seen[0] and seen[0]["fragment_ids"] == [b, a]
    project = db.projects.find_one({"_id": pid})
    assert project["mix"]["revision"] == 2 and project["mix"]["offset_ms"] == 100
    assert project["completed_actions"] == ["Track piano"]
    assert db.fragments.count_documents({"project_id": str(pid)}) == 2
    assert db.fragments.find_one({"_id": ObjectId(a)})["notes"] == "Keep the guitar quiet"


def test_direct_producer_cannot_recreate_the_same_pair(library, monkeypatch):
    from contextlib import nullcontext
    from types import SimpleNamespace
    import json

    import agents
    from agents import producer

    db = library
    pid = ObjectId()
    a, b = [add(db, project_id=str(pid)) for _ in range(2)]
    original = dict(_id=pid, user_id="me", fragment_ids=[b, a], title="Duet",
                    completed_actions=["Intro"], mix={"left": b, "right": a, "revision": 4})
    db.projects.insert_one(original)
    monkeypatch.setenv("POCKET_GROUPING_MODE", "llm")
    monkeypatch.setattr(db.client, "start_session", lambda: nullcontext(
        SimpleNamespace(with_transaction=lambda fn: fn(None))))

    async def agent(db, user_id, fragment_id):
        db_token = producer._current_db.set(db)
        user_token = producer._current_user_id.set(user_id)
        try:
            reply = json.loads(await producer.create_project_from_fragments(
                "Replacement", [a, b], "same key", ["same_song_candidate"]))
            assert reply["already_grouped"] and reply["project_id"] == str(pid)
        finally:
            producer._current_user_id.reset(user_token)
            producer._current_db.reset(db_token)
        return {"decision": "join_project", "project_id": str(pid)}

    monkeypatch.setattr(agents, "group_fragment_with_agents", agent)
    asyncio.run(grouping._memory_and_project_locked(db, "me", a, 0))
    assert list(db.projects.find()) == [original]
    assert db.fragments.count_documents({"project_id": str(pid)}) == 2
