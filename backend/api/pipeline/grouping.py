"""Project grouping for one fragment, and next-action generation.

memory_and_project serializes grouping per user and dispatches on
POCKET_GROUPING_MODE (see fusion_grouping.py).
"""

import asyncio
import json
import logging
import os

from bson import ObjectId

from tools.model_mode import model_first

logger = logging.getLogger(__name__)

# Fields a fragment carries while it belongs to a project. All of them are
# unset when it leaves one.
PROJECT_LINK_FIELDS = (
    "project_id", "project_title", "connection_reason", "connection_types",
    "agent_narrative", "grouping_decided_by", "grouping_decision",
)
UNLINK_PROJECT = {"$unset": dict.fromkeys(PROJECT_LINK_FIELDS, "")}


def _set_step(db, fragment_id: str, user_id: str, step: str):
    db["fragments"].update_one(
        {"_id": ObjectId(fragment_id), "user_id": user_id},
        {"$set": {"pipeline_step": step}},
    )


def _snapshot_for_regroup(db, user_id: str, old_project_id: str) -> dict:
    """Save the project and all links before the first write can fail."""
    project_oid = ObjectId(old_project_id) if ObjectId.is_valid(old_project_id) else None
    project = (
        db["projects"].find_one({"_id": project_oid, "user_id": user_id}) if project_oid else None
    )
    links = {}
    for doc in db["fragments"].find(
        {"user_id": user_id, "project_id": old_project_id}, dict.fromkeys(PROJECT_LINK_FIELDS, 1),
    ):
        links[str(doc["_id"])] = {k: doc[k] for k in PROJECT_LINK_FIELDS if k in doc}

    return {"project": project, "links": links}


def _detach_for_regroup(db, user_id: str, fragment_id: str, old_project_id: str) -> bool:
    project_oid = ObjectId(old_project_id) if ObjectId.is_valid(old_project_id) else None
    result = db["fragments"].update_one(
        {"_id": ObjectId(fragment_id), "user_id": user_id, "project_id": old_project_id},
        UNLINK_PROJECT,
    )
    if not result.matched_count:
        # A concurrent move or deletion supersedes this regroup.
        return False
    if project_oid:
        db["projects"].update_one(
            {"_id": project_oid, "user_id": user_id}, {"$pull": {"fragment_ids": fragment_id}},
        )
    remaining = db["fragments"].count_documents({"user_id": user_id, "project_id": old_project_id})
    if remaining < 2:
        if project_oid:
            db["projects"].delete_one({"_id": project_oid, "user_id": user_id})
        if remaining == 1:
            db["fragments"].update_many({"user_id": user_id, "project_id": old_project_id}, UNLINK_PROJECT)
        logger.info("Dissolved project %s (only %d fragments left)", old_project_id, remaining)
    return True


def _restore_if_ungrouped(db, user_id: str, fragment_id: str, snapshot: dict | None) -> bool:
    """Undo _detach_for_regroup when the agents produced no decision.

    A failed or timed-out run must not cost the user a project. If the agents'
    tools already placed the fragment somewhere, that placement stands.
    """
    if snapshot is None:
        return False
    current = db["fragments"].find_one(
        {"_id": ObjectId(fragment_id), "user_id": user_id}, {"project_id": 1},
    )
    if current is None or current.get("project_id"):
        return False
    project = snapshot["project"]
    if project is not None:
        existing = db["projects"].find_one({"_id": project["_id"], "user_id": user_id}, {"_id": 1})
        if not existing:
            db["projects"].insert_one(project)
    for fid, fields in snapshot["links"].items():
        if fields and ObjectId.is_valid(fid):
            db["fragments"].update_one(
                {"_id": ObjectId(fid), "user_id": user_id, "project_id": {"$exists": False}},
                {"$set": fields},
            )
    if project is None:
        return True
    # The run may have moved or deleted a sibling meanwhile: list only the
    # fragments that point here, and dissolve if fewer than two are left.
    project_id = str(project["_id"])
    members = [
        str(doc["_id"])
        for doc in db["fragments"].find({"user_id": user_id, "project_id": project_id}, {"_id": 1})
    ]
    # Database collection order is not the order of takes in the arrangement.
    current_ids = set(members)
    ordered = [fid for fid in project.get("fragment_ids", []) if fid in current_ids]
    members = list(dict.fromkeys(ordered + members))
    if len(members) < 2:
        db["projects"].delete_one({"_id": project["_id"], "user_id": user_id})
        db["fragments"].update_many({"user_id": user_id, "project_id": project_id}, UNLINK_PROJECT)
        logger.info("No grouping decision for %s; its project could not be kept", fragment_id)
        return False
    db["projects"].update_one(
        {"_id": project["_id"], "user_id": user_id}, {"$set": {"fragment_ids": members}},
    )
    logger.info("No grouping decision for %s; restored its project", fragment_id)
    return True


async def memory_and_project(
    db, user_id: str, fragment_id: str,
    embedding: list[float], t0: float,
    skip_if_grouped: bool = False,
):
    if model_first():
        # No project mutations from agent, note, batch or text edit triggers.
        # Fit proposals are read on demand and membership requires confirmation.
        return
    if not embedding:
        logger.info("Fragment %s has no embedding, skipping agent pipeline", fragment_id)
        return

    from ..deps import get_user_agent_lock
    from .fusion_grouping import HYBRID, record_hybrid_outcome
    user_lock = await get_user_agent_lock(user_id)
    async with user_lock:
        token = HYBRID.set(None)
        try:
            await _memory_and_project_locked(db, user_id, fragment_id, t0, skip_if_grouped)
            hybrid = HYBRID.get()
            if hybrid is not None:
                # Bookkeeping only: a failure here must not fail a grouping
                # that has already been written.
                try:
                    await asyncio.to_thread(record_hybrid_outcome, db, user_id, fragment_id, hybrid)
                except Exception:
                    logger.warning("Recording the hybrid outcome failed for %s", fragment_id, exc_info=True)
        finally:
            HYBRID.reset(token)


async def _memory_and_project_locked(
    db, user_id: str, fragment_id: str, t0: float,
    skip_if_grouped: bool = False,
):
    existing = await asyncio.to_thread(
        db["fragments"].find_one,
        {"_id": ObjectId(fragment_id), "user_id": user_id},
        {"_id": 1, "project_id": 1},
    )
    old_project_id = existing.get("project_id") if existing else None
    if old_project_id and skip_if_grouped:
        _set_step(db, fragment_id, user_id, "Grouped into a project")
        logger.info("Fragment %s already grouped into %s by a sibling run, skipping", fragment_id, old_project_id)
        return
    snapshot = None
    if old_project_id:
        logger.info("Fragment %s removing from project %s for re-evaluation", fragment_id, old_project_id)
        snapshot = await asyncio.to_thread(_snapshot_for_regroup, db, user_id, old_project_id)

    try:
        if old_project_id and not _detach_for_regroup(db, user_id, fragment_id, old_project_id):
            return
        await _group_after_detach(
            db, user_id, fragment_id, t0, snapshot,
            automatic=skip_if_grouped and old_project_id is None,
        )
    except BaseException:
        # Any failure during or after detach, including cancellation, gives the
        # fragment its project back unless something already placed it. A
        # failing restore is logged so it does not hide the original error.
        try:
            _restore_if_ungrouped(db, user_id, fragment_id, snapshot)
        except Exception:
            logger.exception("Restoring the project of %s failed", fragment_id)
        raise


async def _group_after_detach(
    db, user_id: str, fragment_id: str, t0: float, snapshot: dict | None, *, automatic=False,
):
    import importlib
    import time

    from .fusion_grouping import HYBRID, group_by_fusion, grouping_mode, prepare_hybrid

    mode = grouping_mode()
    compact = automatic and mode == "hybrid" and os.getenv("POCKET_COMPACT_GROUPING") == "1"
    if compact:
        other = await asyncio.to_thread(
            db["fragments"].find_one,
            {"user_id": user_id, "_id": {"$ne": ObjectId(fragment_id)}, "status": "ready"},
            {"_id": 1},
        )
        if not other:
            # No relationship can be formed yet. The next upload will see this one.
            logger.info("No other ready recording for automatic grouping")
            return

    # The first ADK import can take several seconds on a new CPU instance.
    await asyncio.to_thread(importlib.import_module, "agents")
    from agents import group_fragment_with_agents
    from agents.producer import (
        _current_db as producer_db_var,
    )
    from agents.producer import (
        _current_user_id as producer_user_var,
    )
    from agents.producer import (
        attach_fragment_to_project,
        create_project_from_fragments,
        generate_next_action,
        generate_project_title,
        refresh_project_score,
    )

    if mode == "fusion" and await group_by_fusion(db, user_id, fragment_id):
        return
    if mode == "hybrid":
        # The agent decides; it is shown the fusion scores (agents/_runner.py).
        HYBRID.set(await prepare_hybrid(db, user_id, fragment_id))

    if compact:
        result = await group_fragment_with_agents(db, user_id, fragment_id, compact=True)
    else:
        result = await group_fragment_with_agents(db, user_id, fragment_id)
    if not result:
        # A timeout or an empty reply is not a decision: record nothing about
        # agreement with the fusion rule, and give back a detached project.
        HYBRID.set(None)
        if _restore_if_ungrouped(db, user_id, fragment_id, snapshot):
            return
    logger.info(
        "Grouping finished for %s after %.1fs, decision=%s",
        fragment_id, time.monotonic() - t0, (result or {}).get("decision"),
    )

    narrative = (result.get("narrative") or "") if result else ""
    if narrative:
        db["fragments"].update_one(
            {"_id": ObjectId(fragment_id), "user_id": user_id},
            {"$set": {"agent_narrative": narrative}},
        )

    post_run = db["fragments"].find_one(
        {"_id": ObjectId(fragment_id), "user_id": user_id},
        {"project_id": 1, "project_title": 1},
    )
    if post_run and post_run.get("project_id"):
        ptitle = post_run.get("project_title", "")
        _set_step(db, fragment_id, user_id, f"Joined project: {ptitle}" if ptitle else "Grouped into a project")
        logger.info("Agent tools already handled fragment %s → project %s", fragment_id, post_run["project_id"])
        pid = str(post_run["project_id"])
        proj = db["projects"].find_one(
            {"_id": ObjectId(pid), "user_id": user_id}, {"rescue_score": 1}
        ) if ObjectId.is_valid(pid) else None
        if proj and proj.get("rescue_score") is None:
            db_token = producer_db_var.set(db)
            user_token = producer_user_var.set(user_id)
            try:
                na = (result or {}).get("next_action")
                await refresh_project_score(
                    project_id=pid,
                    next_action=json.dumps(na, ensure_ascii=False) if na else None,
                )
                logger.info("Backstop rescue score computed for project %s", pid)
            except Exception:
                logger.warning("Backstop rescue score failed for %s", pid, exc_info=True)
            finally:
                producer_db_var.reset(db_token)
                producer_user_var.reset(user_token)
        return

    if not result:
        return

    # The Producer's contract (agents/producer.py, "Output") returns decision,
    # project_id, match_id, reasoning, narrative, connection_types and
    # next_action. "recommendation", "group_with_ids", "target_project_id" and
    # "analysis" are outside it. They are read only so that off-contract
    # output still degrades to a decision.
    rec = result.get("recommendation", {})
    action = result.get("decision") or rec.get("action") or "no_group"
    group_ids = rec.get("group_with_ids", [])
    connection_types = result.get("connection_types") or rec.get("connection_types") or []
    reasoning = result.get("reasoning") or rec.get("reasoning") or ""
    target_project_id = result.get("project_id") or rec.get("target_project_id")

    # An ambiguous bridge is not permission to delete existing projects.
    if action in ("bridge_projects", "needs_user_confirmation"):
        _restore_if_ungrouped(db, user_id, fragment_id, snapshot)
        return
    if action == "new_project" and not group_ids and result.get("match_id"):
        group_ids = [result["match_id"]]
    group_ids = list(dict.fromkeys(
        gid for gid in (group_ids if isinstance(group_ids, list) else [])
        if isinstance(gid, str) and ObjectId.is_valid(gid)
    ))

    if action == "new_project":
        if fragment_id not in group_ids:
            group_ids = [fragment_id] + group_ids
        assigned_docs = db["fragments"].find(
            {"_id": {"$in": [ObjectId(gid) for gid in group_ids]}, "user_id": user_id, "project_id": {"$exists": True}},
            {"_id": 1},
        )
        assigned = {str(d["_id"]) for d in assigned_docs}
        if assigned:
            group_ids = [gid for gid in group_ids if gid not in assigned]

    if action == "no_group" or (action == "new_project" and len(group_ids) < 2):
        logger.info("Pipeline: no grouping for %s (action=%s, ids=%d)", fragment_id, action, len(group_ids))
        return

    logger.info("Pipeline fallback: action=%s ids=%d target=%s", action, len(group_ids), target_project_id)

    db_token = producer_db_var.set(db)
    user_token = producer_user_var.set(user_id)
    try:
        project_id = None
        conn = connection_types or ["similar_emotion"]
        reason = narrative or reasoning

        if action == "new_project":
            _set_step(db, fragment_id, user_id, "Creating a new project...")
            title_resp = await generate_project_title(fragment_ids=group_ids, connection_types=conn)
            title_parsed = json.loads(title_resp) if isinstance(title_resp, str) else title_resp
            title = title_parsed.get("title", "Untitled Project")
            resp = await create_project_from_fragments(
                title=title, fragment_ids=group_ids,
                connection_reason=reason, connection_types=conn,
            )
            parsed = json.loads(resp) if isinstance(resp, str) else resp
            if parsed.get("already_grouped"):
                return
            project_id = parsed.get("project_id")
            logger.info("Created project %s: %s", project_id, title)
        elif action == "join_project" and target_project_id:
            _set_step(db, fragment_id, user_id, "Found a matching project...")
            response = await attach_fragment_to_project(
                fragment_id=fragment_id, project_id=target_project_id,
                connection_reason=reason, connection_types=conn,
            )
            result = json.loads(response) if isinstance(response, str) else response
            if not result or not result.get("attached"):
                return
            project_id = target_project_id
            logger.info("Attached %s to project %s", fragment_id, project_id)

        if project_id:
            try:
                na_resp, score_resp = await asyncio.gather(
                    generate_next_action(project_id=project_id),
                    refresh_project_score(project_id=project_id, next_action=None),
                    return_exceptions=True,
                )
                if not isinstance(na_resp, Exception):
                    na_parsed = json.loads(na_resp) if isinstance(na_resp, str) else na_resp
                    if na_parsed and "action" in na_parsed:
                        await refresh_project_score(
                            project_id=project_id,
                            next_action=json.dumps(na_parsed, ensure_ascii=False),
                        )
            except Exception:
                logger.warning("Rescue score failed for %s", project_id)
    finally:
        producer_db_var.reset(db_token)
        producer_user_var.reset(user_token)


async def generate_next_action_for_project(db, user_id: str, project_id: str) -> dict | None:
    if model_first():
        return {"action": "Replay the parts and note which phrase you want to develop next.",
                "estimated_time": "5 min"}
    from agents.producer import (
        _current_db as producer_db_var,
    )
    from agents.producer import (
        _current_user_id as producer_user_var,
    )
    from agents.producer import (
        generate_next_action,
    )

    db_token = producer_db_var.set(db)
    user_token = producer_user_var.set(user_id)
    try:
        resp = await generate_next_action(project_id=project_id)
        parsed = json.loads(resp) if isinstance(resp, str) else resp
        return parsed if parsed and "action" in parsed else None
    except Exception:
        logger.exception("Failed to generate next action for project %s", project_id)
        return None
    finally:
        producer_db_var.reset(db_token)
        producer_user_var.reset(user_token)
