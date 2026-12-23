"""Opt-in project evidence and isolated draft growth."""

from contextlib import nullcontext
from types import SimpleNamespace

import pytest
from bson import ObjectId

mongomock = pytest.importorskip("mongomock")


def test_stale_foreign_or_mirror_joins_do_not_steal_a_member_or_change_the_mix():
    from tools.project_evolution import append_draft

    db = mongomock.MongoClient().library
    db.client.start_session = lambda: nullcontext(
        SimpleNamespace(with_transaction=lambda fn: fn(None))
    )
    a, b, c, d = [ObjectId() for _ in range(4)]
    old = [str(a), str(b)]
    mix = dict(left=old[0], right=old[1], revision=2, arrangement="answer")
    pid = db.projects.insert_one(
        dict(user_id="u", fragment_ids=old, mix=mix, title="Old")
    ).inserted_id
    for i in [a, b, c, d]:
        db.fragments.insert_one(
            dict(
                _id=i,
                user_id="u",
                status="ready",
                **({"project_id": str(pid)} if i in [a, b] else {}),
            )
        )
    assert not append_draft(db, "v", pid, old, c)
    assert not append_draft(db, "u", pid, old[::-1], c)
    db.projects.update_one({}, {"$set": {"audiotool_project_id": "s"}})
    assert not append_draft(db, "u", pid, old, c)
    db.projects.update_one({}, {"$unset": {"audiotool_project_id": ""}})
    assert append_draft(db, "u", pid, old, c)
    assert not append_draft(db, "u", pid, old, d)
    assert not append_draft(db, "u", pid, old, c)
    assert db.projects.find_one()["mix"] == mix
    assert db.projects.find_one()["fragment_ids"] == old + [str(c)]
    assert db.fragments.find_one({"_id": c})["project_id"] == str(pid)


def test_preview_has_no_other_owner_or_mirror_influence(monkeypatch):
    from tools.project_evolution import previews

    db = mongomock.MongoClient().library
    source = ObjectId()
    good, other, mirror = [ObjectId() for _ in range(3)]
    for key in [good, other, mirror]:
        db.projects.insert_one(
            dict(
                _id=key,
                user_id="v" if key == other else "u",
                fragment_ids=[str(ObjectId()), str(ObjectId())],
                **({"audiotool_project_id": "s"} if key == mirror else {}),
            )
        )
    monkeypatch.setenv("POCKET_PROJECT_FIT_WEIGHTS", "missing.json")
    assert previews(db, "u", source, {str(good), str(other), str(mirror)}) == {}
