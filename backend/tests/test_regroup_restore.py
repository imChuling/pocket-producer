"""A regroup that produces no decision must give the fragment its project back."""

import asyncio
from types import SimpleNamespace

import pytest
from bson import ObjectId


def _matches(doc, flt):
    for key, want in flt.items():
        if isinstance(want, dict) and "$exists" in want:
            if (key in doc) != want["$exists"]:
                return False
        elif isinstance(want, dict) and "$ne" in want:
            if doc.get(key) == want["$ne"]:
                return False
        elif doc.get(key) != want:
            return False
    return True


class Collection:
    def __init__(self, docs=()):
        self.docs = [dict(d) for d in docs]

    def find_one(self, flt, projection=None):
        return next((dict(d) for d in self.docs if _matches(d, flt)), None)

    def find(self, flt, projection=None):
        return [dict(d) for d in self.docs if _matches(d, flt)]

    def count_documents(self, flt):
        return sum(_matches(d, flt) for d in self.docs)

    def insert_one(self, doc):
        self.docs.append(dict(doc))

    def delete_one(self, flt):
        self.docs = [d for d in self.docs if not _matches(d, flt)][:]

    def update_one(self, flt, update):
        for doc in self.docs:
            if _matches(doc, flt):
                self._apply(doc, update)
                return SimpleNamespace(matched_count=1)
        return SimpleNamespace(matched_count=0)

    def update_many(self, flt, update):
        for doc in self.docs:
            if _matches(doc, flt):
                self._apply(doc, update)

    @staticmethod
    def _apply(doc, update):
        doc.update(update.get("$set", {}))
        for key in update.get("$unset", {}):
            doc.pop(key, None)
        for key, value in update.get("$pull", {}).items():
            doc[key] = [v for v in doc.get(key, []) if v != value]
        for key, value in update.get("$addToSet", {}).items():
            if value not in doc.setdefault(key, []):
                doc[key].append(value)


@pytest.fixture
def library():
    pid = ObjectId()
    a, b = ObjectId(), ObjectId()
    link = {"project_id": str(pid), "project_title": "Rain Song", "connection_reason": "same key"}
    db = {
        "projects": Collection([{
            "_id": pid, "user_id": "u1", "title": "Rain Song",
            "fragment_ids": [str(a), str(b)], "completed_actions": [{"action": "Write a bridge"}],
        }]),
        "fragments": Collection([
            {"_id": a, "user_id": "u1", **link},
            {"_id": b, "user_id": "u1", **link},
        ]),
    }
    return db, pid, str(a), str(b)


def _run(monkeypatch, db, fragment_id, agent):
    import agents
    from api.pipeline import grouping

    monkeypatch.delenv("POCKET_GROUPING_MODE", raising=False)
    monkeypatch.setattr(agents, "group_fragment_with_agents", agent)
    asyncio.run(grouping._memory_and_project_locked(db, "u1", fragment_id, 0.0))


@pytest.mark.parametrize("failure", ["no decision", "error"])
def test_a_failed_regroup_restores_the_project_and_its_history(monkeypatch, library, failure):
    db, pid, a, b = library

    async def agent(db, user_id, fragment_id):
        if failure == "error":
            raise RuntimeError("429 RESOURCE_EXHAUSTED")
        return None

    if failure == "error":
        with pytest.raises(RuntimeError):
            _run(monkeypatch, db, a, agent)
    else:
        _run(monkeypatch, db, a, agent)

    (project,) = db["projects"].docs
    assert project["_id"] == pid
    assert project["completed_actions"] == [{"action": "Write a bridge"}]
    assert sorted(project["fragment_ids"]) == sorted([a, b])
    for fid in (a, b):
        fragment = db["fragments"].find_one({"_id": ObjectId(fid)})
        assert fragment["project_id"] == str(pid)
        assert fragment["project_title"] == "Rain Song"


def test_a_placement_made_by_the_agents_is_kept(monkeypatch, library):
    db, pid, a, _ = library
    elsewhere = str(ObjectId())

    async def agent(db, user_id, fragment_id):
        placed = {"$set": {"project_id": elsewhere}}
        db["fragments"].update_one({"_id": ObjectId(fragment_id)}, placed)
        return None

    _run(monkeypatch, db, a, agent)

    assert db["fragments"].find_one({"_id": ObjectId(a)})["project_id"] == elsewhere
    assert db["projects"].docs == []


def test_attaching_to_another_project_leaves_the_previous_one(library):
    import json
    from contextlib import nullcontext

    from agents import producer

    class Database(dict):
        client = SimpleNamespace(start_session=lambda: nullcontext(
            SimpleNamespace(with_transaction=lambda fn: fn(None))))

    db, pid, a, b = library
    db = Database(db)
    other = ObjectId()
    db["projects"].insert_one(
        {"_id": other, "user_id": "u1", "title": "Night Drive", "fragment_ids": []},
    )

    async def attach():
        db_token = producer._current_db.set(db)
        user_token = producer._current_user_id.set("u1")
        try:
            return await producer.attach_fragment_to_project(a, str(other), "same groove", [])
        finally:
            producer._current_db.reset(db_token)
            producer._current_user_id.reset(user_token)

    assert json.loads(asyncio.run(attach()))["attached"] is True
    assert json.loads(asyncio.run(attach()))["attached"] is True
    assert db["projects"].find_one({"_id": other})["connection_reasons"] == ["same groove"]
    ordinary = other
    other = ObjectId()
    db["projects"].insert_one({"_id": other, "user_id": "u1", "audiotool_project_id": "session"})
    assert "error" in json.loads(asyncio.run(attach()))
    other = ordinary
    # Left with one fragment, the previous project dissolves, as in regrouping.
    assert db["projects"].find_one({"_id": pid}) is None
    assert "project_id" not in db["fragments"].find_one({"_id": ObjectId(b)})
    assert db["projects"].find_one({"_id": other})["fragment_ids"] == [a]
    assert db["fragments"].find_one({"_id": ObjectId(a)})["project_id"] == str(other)


@pytest.mark.parametrize("table,method", [("projects", "update_one"), ("fragments", "update_many")])
def test_partial_detach_restores_links_and_project(monkeypatch, library, table, method):
    db, pid, a, b = library
    original = getattr(db[table], method)

    def fail_once(*args, **kwargs):
        monkeypatch.setattr(db[table], method, original)
        raise RuntimeError("interrupted detach")

    monkeypatch.setattr(db[table], method, fail_once)
    with pytest.raises(RuntimeError, match="interrupted detach"):
        _run(monkeypatch, db, a, None)
    _assert_restored(db, pid, a, b)


def test_stale_regroup_stops_when_fragment_was_moved(monkeypatch, library):
    db, pid, a, b = library
    elsewhere = str(ObjectId())
    original = db["fragments"].update_one

    def move_before_detach(flt, update):
        original({"_id": ObjectId(a)}, {"$set": {"project_id": elsewhere}})
        monkeypatch.setattr(db["fragments"], "update_one", original)
        return original(flt, update)

    async def agent(*args):
        pytest.fail("the new placement must not be reconsidered")

    monkeypatch.setattr(db["fragments"], "update_one", move_before_detach)
    _run(monkeypatch, db, a, agent)
    assert db["fragments"].find_one({"_id": ObjectId(a)})["project_id"] == elsewhere
    assert db["fragments"].find_one({"_id": ObjectId(b)})["project_id"] == str(pid)
    assert db["projects"].find_one({"_id": pid})["fragment_ids"] == [a, b]


def _assert_restored(db, pid, a, b):
    (project,) = db["projects"].docs
    assert project["_id"] == pid
    assert sorted(project["fragment_ids"]) == sorted([a, b])
    for fid in (a, b):
        assert db["fragments"].find_one({"_id": ObjectId(fid)})["project_id"] == str(pid)


def test_a_failure_after_the_decision_still_restores(monkeypatch, library):
    from agents import producer

    db, pid, a, b = library
    target = str(ObjectId())

    async def agent(db, user_id, fragment_id):
        return {"decision": "join_project", "project_id": target}

    async def failing_attach(**kwargs):
        raise RuntimeError("429 RESOURCE_EXHAUSTED")

    monkeypatch.setattr(producer, "attach_fragment_to_project", failing_attach)
    with pytest.raises(RuntimeError):
        _run(monkeypatch, db, a, agent)
    _assert_restored(db, pid, a, b)


def test_a_cancelled_regroup_restores(monkeypatch, library):
    db, pid, a, b = library

    async def agent(db, user_id, fragment_id):
        raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        _run(monkeypatch, db, a, agent)
    _assert_restored(db, pid, a, b)


def test_a_restore_keeps_only_fragments_that_still_point_here(monkeypatch, library):
    db, pid, a, b = library

    async def agent(db, user_id, fragment_id):
        # The sibling is deleted while the run is in progress.
        db["fragments"].docs = [d for d in db["fragments"].docs if str(d["_id"]) != b]
        return None

    _run(monkeypatch, db, a, agent)
    assert db["projects"].docs == []
    assert "project_id" not in db["fragments"].find_one({"_id": ObjectId(a)})


def test_a_run_without_a_decision_is_not_recorded_as_one(monkeypatch, library):
    import agents
    from api.pipeline import fusion_grouping, grouping

    db, pid, a, b = library
    recorded = []

    async def agent(db, user_id, fragment_id):
        return None

    async def prepare(db, user_id, fragment_id):
        return {"action": "join_project"}

    monkeypatch.setenv("POCKET_GROUPING_MODE", "hybrid")
    monkeypatch.setattr(agents, "group_fragment_with_agents", agent)
    monkeypatch.setattr(fusion_grouping, "prepare_hybrid", prepare)
    monkeypatch.setattr(
        fusion_grouping, "record_hybrid_outcome", lambda *args: recorded.append(args),
    )

    asyncio.run(grouping.memory_and_project(db, "u1", a, [0.1], 0.0))
    assert recorded == []
    _assert_restored(db, pid, a, b)

def test_restored_project_keeps_musician_order(monkeypatch, library):
    db, pid, a, b = library
    db["projects"].docs[0]["fragment_ids"] = [b, a]

    async def abstain(*args):
        return None

    _run(monkeypatch, db, a, abstain)
    assert db["projects"].find_one({"_id": pid})["fragment_ids"] == [b, a]
