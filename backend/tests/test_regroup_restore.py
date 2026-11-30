"""A regroup that produces no decision must give the fragment its project back."""

import asyncio

import pytest
from bson import ObjectId


def _matches(doc, flt):
    for key, want in flt.items():
        if isinstance(want, dict) and "$exists" in want:
            if (key in doc) != want["$exists"]:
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
                return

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

    from agents import producer

    db, pid, a, b = library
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
    assert db["projects"].find_one({"_id": pid})["fragment_ids"] == [b]
    assert db["projects"].find_one({"_id": other})["fragment_ids"] == [a]
    assert db["fragments"].find_one({"_id": ObjectId(a)})["project_id"] == str(other)
