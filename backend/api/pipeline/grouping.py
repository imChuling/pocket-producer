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
from tools.project_store import has_saved_work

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


def _finish_regroup(db, user_id: str, fragment_id: str, previous: dict) -> None:
    """Resolve the temporary unlink against the actual placement, not an agent reply.

    The project and the other members stay in place throughout inference. Only
    the edited fragment's link fields may need restoring. In particular, never
    replace a concurrent mix save or a completed action with an old snapshot.
    """
    pid = previous["project_id"]
    if not ObjectId.is_valid(pid):
        return
    projects, fragments = db["projects"], db["fragments"]
    owner = {"_id": ObjectId(pid), "user_id": user_id}
    source = {"_id": ObjectId(fragment_id), "user_id": user_id}
    # An explicit creator instruction in Fusion mode can still separate an
    # unsaved pair. An ordinary abstention does not request a membership edit.
    current = fragments.find_one(source, {"grouping_decision": 1})
    decision = (current or {}).get("grouping_decision") or {}
    standalone = (decision.get("decided_by") == "creator_note"
                  and decision.get("note_reading") == "stands_alone")
    for _ in range(3):
        project = projects.find_one(owner, {"fragment_ids": 1, "mix": 1, "completed_actions": 1, "skipped_actions": 1})
        if not project or fragment_id not in project.get("fragment_ids", []):
            return  # Another writer removed this member or project.
        # A completed agent write, concurrent move or deletion takes precedence.
        separate = standalone and not has_saved_work(project)
        if not separate:
            restore = {"$set": {k: previous[k] for k in PROJECT_LINK_FIELDS if k in previous}}
            missing = {k: "" for k in PROJECT_LINK_FIELDS if k not in previous}
            if missing:
                restore["$unset"] = missing
            fragments.update_one({**source, "project_id": {"$exists": False}}, restore)
        if has_saved_work(project):
            return
        # Another instance may be regrouping a sibling. Its temporarily
        # absent link is not evidence that the sibling left the project.
        ids = project["fragment_ids"]
        members = fragments.find(
            {"user_id": user_id, "_id": {"$in": [ObjectId(i) for i in ids if ObjectId.is_valid(i)]}},
            {"project_id": 1},
        )
        retained = {
            str(m["_id"]) for m in members
            if m.get("project_id") == pid or (
                not m.get("project_id") and not (separate and str(m["_id"]) == fragment_id)
            )
        }
        remaining = [fid for fid in ids if fid in retained]
        if len(remaining) >= 2 and remaining == ids:
            return

        # Retry if another writer saved a different mix or changed membership.
        match = {**owner, "fragment_ids": ids, "mix": project.get("mix", {"$exists": False})}
        for key in ("completed_actions", "skipped_actions"):
            match[key] = project.get(key, {"$exists": False})
        if len(remaining) < 2:
            deleted = projects.delete_one(match)
            if deleted.deleted_count:
                fragments.update_many({"user_id": user_id, "project_id": pid}, UNLINK_PROJECT)
                return
        else:
            change = {"$set": {"fragment_ids": remaining}}
            if projects.update_one(match, change).matched_count:
                return
    raise RuntimeError("Project changed repeatedly during regrouping")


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
        dict.fromkeys(PROJECT_LINK_FIELDS, 1),
    )
    old_project_id = existing.get("project_id") if existing else None
    if old_project_id and skip_if_grouped:
        _set_step(db, fragment_id, user_id, "Grouped into a project")
        logger.info("Fragment %s already grouped into %s by a sibling run, skipping", fragment_id, old_project_id)
        return
    if not old_project_id:
        await _group_after_detach(db, user_id, fragment_id, t0, None, automatic=skip_if_grouped)
        return

    # Do not even temporarily detach an arrangement the musician has worked on.
    # A save during inference is checked again inside each membership transaction.
    if ObjectId.is_valid(old_project_id):
        project = db["projects"].find_one({"_id": ObjectId(old_project_id), "user_id": user_id})
        if project and has_saved_work(project):
            return

    # Keep the project visible and its other members assigned. This also
    # makes creating the same pair hit the normal already-grouped guard.
    try:
        unlinked = db["fragments"].update_one(
            {"_id": ObjectId(fragment_id), "user_id": user_id, "project_id": old_project_id},
            UNLINK_PROJECT,
        )
        if not unlinked.matched_count:
            return
        await _group_after_detach(db, user_id, fragment_id, t0, old_project_id)
    except BaseException:
        try:
            _finish_regroup(db, user_id, fragment_id, existing)
        except Exception:
            logger.exception("Restoring the project of %s failed", fragment_id)
        raise
    _finish_regroup(db, user_id, fragment_id, existing)


async def _group_after_detach(
    db, user_id: str, fragment_id: str, t0: float, old_project_id: str | None, *, automatic=False,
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
        return
    if action == "join_project" and old_project_id and target_project_id == old_project_id:
        # The original membership is still reserved. Preserve its history.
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
