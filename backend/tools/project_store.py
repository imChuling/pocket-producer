"""Shared project persistence without agent initialization or model calls."""

import asyncio
import json
from datetime import UTC, datetime
from typing import Any

from bson import ObjectId

from tools.library_review import grounded_action
from tools.rescue_score import compute_rescue_score


def has_saved_work(project):
    return any(project.get(key) for key in ("mix", "completed_actions", "skipped_actions"))


def previous_projects(db, user_id, ids, session):
    # During inference the edited fragment may be temporarily unlinked. The
    # project still owns it. Never mistake an Audiotool mirror for its owner.
    return list(db["projects"].find({
        "user_id": user_id, "fragment_ids": {"$in": ids},
        "audiotool_project_id": {"$exists": False},
    }, session=session))


def release_member(db, project, fid, session):
    """Update the old project inside the same transaction as the new link.

    Callers must first check saved work or an explicit removal confirmation.
    Count the project's members, including any sibling being reconsidered.
    """
    from api.pipeline.grouping import UNLINK_PROJECT

    options = {"session": session} if session is not None else {}
    owner = {"_id": project["_id"], "user_id": project["user_id"]}
    remaining = [item for item in project["fragment_ids"] if item != fid]
    if len(remaining) < 2:
        db["projects"].delete_one(owner, **options)
        db["fragments"].update_many(
            {"user_id": project["user_id"], "project_id": str(project["_id"]),
             "_id": {"$ne": ObjectId(fid)}}, UNLINK_PROJECT, **options)
        return True

    stale = dict.fromkeys(("next_action", "score_breakdown", "rescue_score", "sections",
                           "connection_reasons", "connection_types"), "")
    mix = project.get("mix") or {}
    if fid in (mix.get("left"), mix.get("right")):
        stale["mix"] = ""
    db["projects"].update_one(owner, {
        "$set": {"fragment_ids": remaining, "last_activity_at": datetime.now(UTC)},
        "$unset": stale,
    }, **options)
    return False


async def create(
    db, user_id, oids, title, connection_reason, connection_types, *,
    ready_audio_only=False, initial_mix=None
):
    # An asyncio lock only covers one Cloud Run instance. Run the membership
    # check and both writes in an Atlas transaction. A write conflict retries
    # the check against the winner's membership without replaying Gemini.
    def commit(session):
        owned = {"_id": {"$in": oids}, "user_id": user_id}
        if ready_audio_only:
            owned.update(status="ready", type="audio")
        fragments = db["fragments"]
        if not oids or fragments.count_documents(owned, session=session) != len(oids):
            return {"error": "one_or_more_fragments_not_found"}
        fields = {"project_id": 1, "separated_from": 1}
        members = list(fragments.find(owned, fields, session=session))
        already = [m for m in members if m.get("project_id")]
        if already:
            return {
                "project_id": str(already[0]["project_id"]),
                "already_grouped": True,
                "hint": "Some fragments already belong to this project. Use "
                "attach_fragment_to_project for the remaining ones instead.",
            }

        ids = [str(oid) for oid in oids]
        if not ready_audio_only and any(
            set(m.get("separated_from", [])) & set(ids) for m in members
        ):
            return {"error": "separated_by_creator"}
        previous = previous_projects(db, user_id, ids, session)
        for prior in previous:
            if has_saved_work(prior) or len(set(prior["fragment_ids"]) & set(ids)) != 1:
                return {"error": "project_reserved"}
        for prior in previous:
            fid = next(item for item in ids if item in prior["fragment_ids"])
            release_member(db, prior, fid, session)

        now = datetime.now(UTC)
        project = {
            "user_id": user_id,
            "title": title.strip()[:80] or "Untitled Project",
            "fragment_ids": ids,
            "connection_reasons": [connection_reason],
            "connection_types": sorted(set(connection_types)),
            "sections": [],
            "rescue_score": None,
            "last_activity_at": now,
            "created_at": now,
        }
        if initial_mix is not None:
            project["mix"] = initial_mix
        result = db["projects"].insert_one(project, session=session)
        project_id = str(result.inserted_id)
        attached = fragments.update_many(
            {**owned, "project_id": {"$exists": False}},
            {
                "$set": {
                    "project_id": project_id,
                    "project_title": project["title"],
                    "connection_reason": connection_reason,
                    "connection_types": sorted(set(connection_types)),
                }
            },
            session=session,
        )
        if attached.matched_count != len(oids):
            raise RuntimeError("Incomplete project membership")
        return {"project_id": project_id, "title": project["title"]}

    def create():
        with db.client.start_session() as session:
            return session.with_transaction(commit)

    return await asyncio.to_thread(create)


async def refresh_score(db, user_id, project_oid, next_action=None):
    project_id = str(project_oid)
    project = await asyncio.to_thread(
        db["projects"].find_one,
        {"_id": project_oid, "user_id": user_id},
    )
    if not project:
        return {"error": "project_not_found"}

    fragment_ids = [
        ObjectId(fid) for fid in project.get("fragment_ids", []) if ObjectId.is_valid(str(fid))
    ]
    fragments = await asyncio.to_thread(
        lambda: list(
            db["fragments"].find(
                {"_id": {"$in": fragment_ids}, "user_id": user_id},
                {"embedding": 0, "representations": 0},
            )
        )
    )
    score_data = compute_rescue_score(fragments, project_id)
    sections = sorted(
        {
            f.get("structure_hint", "").replace("_candidate", "").replace("_", " ")
            for f in fragments
            if f.get("structure_hint")
        }
    )
    update: dict[str, Any] = {
        "rescue_score": score_data.get("rescue_score"),
        "score_breakdown": score_data.get("components"),
        "sections": sections,
        "last_activity_at": datetime.now(UTC),
    }

    parsed_action = None
    if next_action:
        try:
            parsed_action = json.loads(next_action) if isinstance(next_action, str) else next_action
        except (json.JSONDecodeError, TypeError):
            parsed_action = {"action": str(next_action), "estimated_time": "30 min"}
    if parsed_action:
        update["next_action"] = grounded_action(parsed_action, fragments)

    await asyncio.to_thread(
        db["projects"].update_one,
        {"_id": project_oid, "user_id": user_id},
        {"$set": update},
    )
    return {"project_id": project_id, **update}
