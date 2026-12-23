import asyncio
import hashlib
import json
import logging
from datetime import UTC, datetime
from typing import Literal

from bson import BSON, ObjectId
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, field_validator
from pymongo.errors import DuplicateKeyError

from tools.model_mode import model_first

from ..analysis_status import analysis_stalled, grouping_pending
from ..auth import verify_firebase_token
from ..deps import get_db, limiter, parse_object_id

logger = logging.getLogger(__name__)


class CompleteActionRequest(BaseModel):
    note: str = Field(default="", max_length=2000)  # what the creator did


class AudiotoolLinkRequest(BaseModel):
    audiotool_project_id: str
    display_name: str = ""
    fragment_id: str
    insertion_id: str | None = Field(default=None, min_length=1)


class AudiotoolUnlinkRequest(BaseModel):
    audiotool_project_id: str
    fragment_id: str
    insertion_id: str | None = Field(default=None, min_length=1)


router = APIRouter(prefix="/api/projects", tags=["projects"])

SKIPPED_ACTIONS_LIMIT = 20
COMPLETED_ACTIONS_LIMIT = 50


@router.get("")
@limiter.limit("30/minute")
async def list_projects(request: Request, user_id: str = Depends(verify_firebase_token)):
    db = get_db()
    def _sync():
        # Check activity first so a grouping that finishes during this read
        # either appears in the list below or causes one more refresh.
        now = datetime.now(UTC)
        active = db["fragments"].find(
            {"user_id": user_id, "$or": [{"status": "processing"}, {"grouping_pending": True}]},
            {"status": 1, "pipeline_step": 1, "analysis_started_at": 1,
             "created_at": 1, "grouping_pending": 1},
        )
        pending = any(
            grouping_pending(f, now)
            or (f.get("status") == "processing" and f.get("pipeline_step") not in ("done", "error")
                and not analysis_stalled(f, now))
            for f in active
        )
        projects = list(
            db["projects"].find({"user_id": user_id})
            .sort([("rescue_score", -1), ("_id", -1)]).limit(50)
        )
        for project in projects:
            project["_id"] = str(project["_id"])
        result = {"projects": projects, "analysis_pending": pending}
        if model_first():
            result["model_first"] = True
        return result

    return await asyncio.to_thread(_sync)


def _link_audiotool_sync(db, user_id, body):
    source = {"_id": parse_object_id(body.fragment_id, "fragment_id"), "user_id": user_id}
    if db["fragments"].find_one(source, {"_id": 1}) is None:
        raise HTTPException(status_code=404, detail="Fragment not found")
    result = _change_audiotool_placement(db, user_id, body, link=True)
    # A concurrent fragment deletion may have cleaned the mirrors before this
    # write landed, so check again and undo the link if the fragment is gone.
    if db["fragments"].find_one(source, {"_id": 1}) is None:
        _change_audiotool_placement(db, user_id, body, link=False)
        raise HTTPException(status_code=404, detail="Fragment not found")
    return result


def _create_audiotool_project(projects, session, placement, title, now):
    # The _id is derived from (user, Audiotool project), so simultaneous first
    # inserts across API workers collide on Mongo's unique _id and one wins.
    # Mirrors created earlier keep their original ObjectId and title.
    key = json.dumps([session["user_id"], session["audiotool_project_id"]]).encode()
    project_id = ObjectId(hashlib.sha256(key).digest()[:12])
    projects.insert_one({
        **session,
        "_id": project_id,
        "title": title,
        "fragment_ids": [placement["fragment_id"]],
        "audiotool_insertions": [placement],
        "connection_reasons": ["Inserted into this Audiotool session"],
        "connection_types": ["audiotool_session"],
        "sections": [],
        "rescue_score": None,
        "last_activity_at": now,
        "created_at": now,
    })
    return {"project_id": str(project_id), "title": title}


def _change_audiotool_placement(db, user_id, body, *, link):
    projects = db["projects"]
    session = {"user_id": user_id, "audiotool_project_id": body.audiotool_project_id}
    placement = {"fragment_id": body.fragment_id, "insertion_id": body.insertion_id}
    if link:
        title = f"Audiotool: {body.display_name.strip() or body.audiotool_project_id}"[:80]
    for _ in range(32):
        project = projects.find_one(session)
        now = datetime.now(UTC)
        if project is None:
            if not link:
                return {"unlinked": False}
            try:
                return _create_audiotool_project(projects, session, placement, title, now)
            except DuplicateKeyError:
                continue

        placements = list(project.get("audiotool_insertions") or [])
        recorded = {p["fragment_id"] for p in placements}
        # A fragment_ids entry with no insertion record is one legacy membership
        # (insertion_id None). Older clients can still add or remove it alongside
        # independently addressable regions.
        placements.extend(
            {"fragment_id": fid, "insertion_id": None}
            for fid in project.get("fragment_ids", []) if fid not in recorded
        )
        if link:
            response = {"project_id": str(project["_id"]), "title": project.get("title", title)}
            if placement in placements:
                return response
            placements.append(placement)
        else:
            if placement not in placements:
                return {"unlinked": False}
            placements.remove(placement)
            response = {"unlinked": True, "project_deleted": not placements}

        # Both the update and the delete are conditioned on the snapshot. A racing
        # addition, removal or fragment deletion makes the write miss, and the loop
        # reads again before it writes or deletes the mirror.
        snapshot = {
            **session,
            "_id": project["_id"],
            "fragment_ids": project.get("fragment_ids"),
            "audiotool_insertions": project.get("audiotool_insertions"),
        }
        if placements:
            members = list(dict.fromkeys(p["fragment_id"] for p in placements))
            saved = projects.update_one(snapshot, {"$set": {
                "fragment_ids": members, "audiotool_insertions": placements, "last_activity_at": now,
            }}).matched_count
        else:
            saved = projects.delete_one(snapshot).deleted_count
        if saved:
            return response
    raise HTTPException(status_code=503, detail="Concurrent project update. Please retry.")


@router.post("/audiotool-session")
@limiter.limit("30/minute")
async def link_audiotool_fragment(
    request: Request,
    body: AudiotoolLinkRequest,
    user_id: str = Depends(verify_firebase_token),
):
    """Record an Audiotool insertion in the Projects view.

    Finds or creates the project mirroring this Audiotool session and adds
    the inserted fragment to its fragment_ids.

    The fragment document is left untouched. Stamping project_id on it would
    make the capture pipeline's duplicate-group guard reuse the session
    project for thematic grouping.
    """
    db = get_db()
    return await asyncio.to_thread(_link_audiotool_sync, db, user_id, body)


def _unlink_audiotool_sync(db, user_id, body):
    return _change_audiotool_placement(db, user_id, body, link=False)


@router.post("/audiotool-session/unlink")
@limiter.limit("30/minute")
async def unlink_audiotool_fragment(
    request: Request,
    body: AudiotoolUnlinkRequest,
    user_id: str = Depends(verify_firebase_token),
):
    """Undo the project-side record of an Audiotool insertion.

    - Removes one placement.
    - The fragment stays visible while another placement of it remains.
    - Removing the last placement deletes the empty mirror project.
    """
    db = get_db()
    return await asyncio.to_thread(_unlink_audiotool_sync, db, user_id, body)


class MixSettings(BaseModel):
    arrangement: Literal["layer", "answer"] = "layer"
    left: str = Field(pattern="^[0-9a-f]{24}$")
    right: str = Field(pattern="^[0-9a-f]{24}$")
    balance: int = Field(ge=0, le=100)
    offset_ms: int = Field(ge=-1250, le=1250)
    semitones: int = Field(default=0, ge=-6, le=6)
    loop: bool
    revision: int = Field(ge=0, le=2147483646)
    follow_drift: bool = True
    drift_ms: list[int] | None = Field(default=None,min_length=5,max_length=5)

    @field_validator("drift_ms")
    @classmethod
    def bounded_drift(cls, values):
        if values is not None and any(abs(b-a)>160 for a,b in zip([0]+values,values)):
            raise ValueError("Each two-second interval permits at most 160 ms of adjustment")
        return values


@router.post("/{project_id}/mix")
@limiter.limit("30/minute")
async def save_mix(request: Request, project_id: str, body: MixSettings,
                   user_id: str = Depends(verify_firebase_token)):
    db = get_db()
    if body.left == body.right:
        raise HTTPException(422, "Choose two different recordings")
    pair = [body.left, body.right]
    query = {
        "_id": parse_object_id(project_id, "project_id"),
        "user_id": user_id,
        "audiotool_project_id": {"$exists": False},
        "mix.revision": body.revision if body.revision else {"$exists": False},
    }
    if model_first():
        query.update(fragment_ids=pair, connection_types=["cross_role_fit"])
    else:
        # Align the entrances only. Never infer a tempo curve in a library mix.
        if any(body.drift_ms or []):
            raise HTTPException(422, "Only the start time can change")
        query.update(fragment_ids={"$all": pair})
    sources = {
        "_id": {"$in": [ObjectId(x) for x in pair]}, "user_id": user_id,
        "type": "audio", "status": "ready", "audio_url": {"$exists": True, "$nin": [None, ""]},
    }
    if await asyncio.to_thread(db["fragments"].count_documents, sources) != 2:
        raise HTTPException(409, "The two recordings are no longer available.")
    # Replace rather than merge. Settings from a previous pair must not leak.
    mix = {**body.model_dump(exclude_unset=True), "revision": body.revision + 1}
    result = await asyncio.to_thread(
        db["projects"].update_one, query,
        {"$set": {"mix": mix, "last_activity_at": datetime.now(UTC)}},
    )
    if not result.matched_count:
        raise HTTPException(409, "Project or mix changed. Reopen the project.")
    return mix


class RemoveFragmentRequest(BaseModel):
    fragment_id: str
    removal_token: str = Field(min_length=64, max_length=64)


def _removal_token(project):
    # Compare the exact work the confirmation covers, even at the action history limit.
    snapshot = {key: project.get(key) for key in (
        "_id", "title", "fragment_ids", "mix", "completed_actions", "skipped_actions",
    )}
    return hashlib.sha256(BSON.encode(snapshot)).hexdigest()


@router.post("/{project_id}/remove-fragment")
@limiter.limit("30/minute")
async def remove_fragment(request: Request, project_id: str, body: RemoveFragmentRequest,
                          user_id: str = Depends(verify_firebase_token)):
    """Remove membership only. Never delete Library items or change a DAW session."""
    from api.pipeline.grouping import UNLINK_PROJECT
    from tools.project_store import release_member

    db = get_db()
    pid = parse_object_id(project_id, "project_id")
    oid = parse_object_id(body.fragment_id, "fragment_id")
    fid = str(oid)

    def commit(session):
        project = db["projects"].find_one({
            "_id": pid, "user_id": user_id, "audiotool_project_id": {"$exists": False},
        }, session=session)
        if not project or fid not in project.get("fragment_ids", []):
            raise HTTPException(404, "Project member not found")
        ids = project["fragment_ids"]
        members = {"user_id": user_id, "project_id": str(pid), "_id": {"$in": [ObjectId(i) for i in ids]}}
        if (_removal_token(project) != body.removal_token
                or db["fragments"].count_documents(members, session=session) != len(ids)):
            raise HTTPException(409, "Project changed. Review the project and try again.")

        dissolved = release_member(db, project, fid, session)
        source = {"_id": oid, "user_id": user_id, "project_id": str(pid)}
        change = {**UNLINK_PROJECT}
        if not dissolved:
            change["$addToSet"] = {"removed_project_ids": str(pid)}
        elif len(ids) == 2:
            # Remember the pair on both sides. A rescan may start from either end.
            other = next(item for item in ids if item != fid)
            change["$addToSet"] = {"separated_from": other}
            db["fragments"].update_one(
                {"_id": ObjectId(other), "user_id": user_id},
                {"$addToSet": {"separated_from": fid}}, session=session)
        if not db["fragments"].update_one(source, change, session=session).matched_count:
            raise HTTPException(409, "Project changed. Review the project and try again.")
        return {"dissolved": dissolved}

    def remove():
        with db.client.start_session() as session:
            return session.with_transaction(commit)

    return await asyncio.to_thread(remove)


@router.get("/{project_id}")
@limiter.limit("30/minute")
async def get_project(request: Request, project_id: str, user_id: str = Depends(verify_firebase_token)):
    db = get_db()
    oid = parse_object_id(project_id, "project_id")

    def _sync():
        project = db["projects"].find_one({"_id": oid, "user_id": user_id})
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")
        project["removal_token"] = _removal_token(project)
        project["_id"] = str(project["_id"])

        fragment_ids = project.get("fragment_ids", [])
        if fragment_ids:
            oids = [ObjectId(fid) for fid in fragment_ids if ObjectId.is_valid(fid)]
            fragments = list(
                db["fragments"].find(
                    {"_id": {"$in": oids}, "user_id": user_id},
                    {"embedding": 0, "representations": 0},
                )
            )
            now = datetime.now(UTC)
            for f in fragments:
                f["_id"] = str(f["_id"])
                if model_first():
                    f["model_first"] = True
                f["analysis_stalled"] = analysis_stalled(f, now)
                f["grouping_pending"] = grouping_pending(f, now)
            order = {str(fid): i for i, fid in enumerate(fragment_ids)}
            fragments.sort(key=lambda item: order[item["_id"]])
            project["fragments"] = fragments
        else:
            project["fragments"] = []

        return project

    return await asyncio.to_thread(_sync)


@router.post("/{project_id}/complete-action")
@limiter.limit("10/minute")
async def complete_action(
    request: Request,
    project_id: str,
    body: CompleteActionRequest,
    user_id: str = Depends(verify_firebase_token),
):
    """Mark the current next_action as done, refresh the score and generate a new action."""
    db = get_db()
    oid = parse_object_id(project_id, "project_id")
    project = await asyncio.to_thread(
        db["projects"].find_one, {"_id": oid, "user_id": user_id}
    )
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    old_action = project.get("next_action")

    await asyncio.to_thread(
        db["projects"].update_one,
        {"_id": oid, "user_id": user_id},
        {
            "$push": {
                "completed_actions": {
                    "$each": [{
                        "action": old_action,
                        "note": body.note,
                        "completed_at": datetime.now(UTC),
                    }],
                    "$slice": -COMPLETED_ACTIONS_LIMIT,
                }
            },
            "$set": {"last_activity_at": datetime.now(UTC)},
        },
    )

    from tools.rescue_score import compute_rescue_score

    frag_ids = [ObjectId(fid) for fid in project.get("fragment_ids", []) if ObjectId.is_valid(str(fid))]
    fragments = await asyncio.to_thread(
        lambda: list(db["fragments"].find({"_id": {"$in": frag_ids}, "user_id": user_id}, {"embedding": 0}))
    )
    score_data = compute_rescue_score(fragments, project_id)

    from api.pipeline import _generate_next_action

    new_action = await _generate_next_action(db, user_id, project_id)

    await asyncio.to_thread(
        db["projects"].update_one,
        {"_id": oid, "user_id": user_id},
        {
            "$set": {
                "rescue_score": score_data.get("rescue_score"),
                "score_breakdown": score_data.get("components"),
                "next_action": new_action,
            }
        },
    )

    return {
        "completed": old_action,
        "new_action": new_action,
        "rescue_score": score_data.get("rescue_score"),
    }


@router.post("/{project_id}/skip-action")
@limiter.limit("10/minute")
async def skip_action(
    request: Request,
    project_id: str,
    user_id: str = Depends(verify_firebase_token),
):
    """Skip the current next_action and generate a different one."""
    db = get_db()
    oid = parse_object_id(project_id, "project_id")
    project = await asyncio.to_thread(
        db["projects"].find_one, {"_id": oid, "user_id": user_id}
    )
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    from api.pipeline import _generate_next_action

    # Recorded before the replacement is generated, so the new suggestion can
    # take this skip into account.
    skipped = project.get("next_action")
    if skipped:
        await asyncio.to_thread(
            db["projects"].update_one,
            {"_id": oid, "user_id": user_id},
            {"$push": {"skipped_actions": {
                "$each": [{"action": skipped, "skipped_at": datetime.now(UTC)}],
                "$slice": -SKIPPED_ACTIONS_LIMIT,
            }}},
        )

    new_action = await _generate_next_action(db, user_id, project_id)

    await asyncio.to_thread(
        db["projects"].update_one,
        {"_id": oid, "user_id": user_id},
        {"$set": {"next_action": new_action}},
    )

    return {"new_action": new_action}
