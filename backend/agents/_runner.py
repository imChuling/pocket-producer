"""ADK Runner for the Producer → Memory agent pipeline.

Entry point: group_fragment_with_agents(db, user_id, fragment_id).

The full workflow uses Memory as an AgentTool. The compact workflow supplies
precomputed evidence to both agents and checks the proposal before writing.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from bson import ObjectId
from google.adk.agents.invocation_context import LlmCallsLimitExceededError
from google.adk.agents.run_config import RunConfig
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types

from tools.generation import GenerationLimitError, grouping_budget

from .memory import _current_db as memory_db_var
from .memory import _current_user_id as memory_user_var
from .producer import _current_db as producer_db_var
from .producer import _current_user_id as producer_user_var
from .producer import producer_agent

logger = logging.getLogger(__name__)

# A grouping run makes about twenty model round trips; a shorter limit can cut
# it off after its tools have grouped the fragment but before the narrative.
AGENT_TIMEOUT_SECONDS = 240
MAX_GROUPING_TURNS = 24

_runner: Runner | None = None


def _get_runner() -> Runner:
    global _runner
    if _runner is None:
        _runner = Runner(
            agent=producer_agent,
            app_name="pocket_producer",
            session_service=InMemorySessionService(),
        )
    return _runner


def _try_parse_json(text: str | None) -> dict[str, Any] | None:
    if not text:
        return None
    stripped = text.strip()
    if stripped.startswith("```"):
        lines = stripped.splitlines()
        stripped = "\n".join(lines[1:-1])
    try:
        parsed = json.loads(stripped)
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        start = stripped.find("{")
        end = stripped.rfind("}")
        if start != -1 and end != -1 and end > start:
            try:
                parsed = json.loads(stripped[start : end + 1])
                return parsed if isinstance(parsed, dict) else None
            except json.JSONDecodeError:
                return None
    return None


async def group_fragment_with_agents(
    db: Any,
    user_id: str,
    fragment_id: str,
    *, compact: bool = False,
) -> dict[str, Any] | None:
    """Run the Producer → Memory pipeline for a processed fragment.

    Returns the Producer's final JSON as a dict, or None when the run times
    out (AGENT_TIMEOUT_SECONDS) or the reply holds no JSON object.

    Both agents' ContextVars are set for the run, so their tools can reach
    the DB and scope every query to user_id.
    """
    mem_user_token = memory_user_var.set(user_id)
    mem_db_token = memory_db_var.set(db)
    prod_user_token = producer_user_var.set(user_id)
    prod_db_token = producer_db_var.set(db)

    session = None
    try:
        from .memory import _CONTEXT_FIELDS

        frag_doc = await asyncio.to_thread(
            db["fragments"].find_one,
            {"_id": ObjectId(fragment_id), "user_id": user_id},
            _CONTEXT_FIELDS if compact else {
                "title": 1, "text": 1, "notes": 1, "comments": 1, "tags": 1, "emotions": 1,
                "themes": 1, "key": 1, "bpm": 1,
            },
        )
        context_parts = [f"fragment_id={fragment_id}"]
        if frag_doc:
            if frag_doc.get("title"):
                context_parts.append(f"title: {frag_doc['title']}")
            if frag_doc.get("text"):
                context_parts.append(f"text: {frag_doc['text']}")
            if frag_doc.get("notes"):
                context_parts.append(f"creator_notes: {frag_doc['notes']}")
            if frag_doc.get("comments"):
                lines = []
                for c in frag_doc["comments"]:
                    stamp = c.get("created_at")
                    stamp_str = stamp.strftime("%Y-%m-%d") if hasattr(stamp, "strftime") else str(stamp)[:10]
                    lines.append(f"  [{stamp_str}] {c.get('text', '')}")
                context_parts.append("creator_comments (thoughts over time, newest last):\n" + "\n".join(lines))
            if frag_doc.get("tags"):
                context_parts.append(f"tags: {', '.join(frag_doc['tags'])}")
            if frag_doc.get("emotions"):
                context_parts.append(f"emotions: {', '.join(frag_doc['emotions'])}")

        settings_doc = await asyncio.to_thread(
            db["user_settings"].find_one,
            {"user_id": user_id},
            {"match_mode": 1},
        )
        match_mode = (settings_doc or {}).get("match_mode", "balanced")
        if compact:
            from .compact import group_new_recording

            proposal = await group_new_recording(db, user_id, fragment_id, frag_doc, match_mode)
            if proposal is not None:
                return proposal

        runner = _get_runner()
        session = await runner.session_service.create_session(
            app_name="pocket_producer",
            user_id=user_id,
        )
        match_mode_hints = {
            "strict": (
                "Match mode: STRICT. Only group fragments on high-confidence "
                "same_song_candidate evidence. When uncertain, prefer no_group "
                "over speculative connections."
            ),
            "balanced": "Match mode: BALANCED. Apply the default grouping guidance.",
            "loose": (
                "Match mode: LOOSE. The creator wants to see more speculative "
                "connections: related_theme or similar_emotion with medium "
                "confidence may justify grouping. Still never group against "
                "explicit creator intent."
            ),
        }

        prompt = (
            f"Process this newly tagged fragment.\n"
            f"{chr(10).join(context_parts)}\n\n"
            "Call the memory tool for relationship discovery, "
            "then decide on project grouping. "
            "If the creator left notes or comments, weigh them heavily; they "
            "express intent. Comments are timestamped thoughts; later comments "
            "reflect the creator's most current thinking.\n"
            f"{match_mode_hints.get(match_mode, match_mode_hints['balanced'])}"
        )
        # Both return "" unless their flags are on, so the default prompt is unchanged.
        from api.pipeline.fusion_grouping import HYBRID, hybrid_prompt_block
        from tools.edit_context import user_edit_context

        prompt += hybrid_prompt_block(HYBRID.get())
        prompt += await asyncio.to_thread(user_edit_context, db, user_id, "grouping")

        message = types.Content(
            role="user",
            parts=[types.Part(text=prompt)],
        )

        async def _run():
            _final = None
            _count = 0
            async for event in runner.run_async(
                user_id=user_id,
                session_id=session.id,
                new_message=message,
                run_config=RunConfig(max_llm_calls=MAX_GROUPING_TURNS),
            ):
                _count += 1
                author = getattr(event, "author", "?")
                if event.content and event.content.parts:
                    for part in event.content.parts:
                        if getattr(part, "function_call", None):
                            logger.info(
                                "Agent tool call: agent=%s tool=%s",
                                author,
                                part.function_call.name,
                            )
                        if event.is_final_response() and getattr(part, "text", None):
                            _final = part.text
            return _final, _count

        try:
            with grouping_budget(MAX_GROUPING_TURNS):
                final_text, event_count = await asyncio.wait_for(_run(), timeout=AGENT_TIMEOUT_SECONDS)
        except (GenerationLimitError, LlmCallsLimitExceededError):
            logger.warning("Grouping stopped at a generation limit")
            return None
        except TimeoutError:
            logger.warning(
                "Agent pipeline timed out (%ds) for fragment %s", AGENT_TIMEOUT_SECONDS, fragment_id
            )
            return None

        result = _try_parse_json(final_text)
        logger.info(
            "Producer pipeline completed for %s: events=%d parsed=%s",
            fragment_id,
            event_count,
            bool(result),
        )
        return result

    finally:
        if session is not None:
            try:
                await runner.session_service.delete_session(
                    app_name="pocket_producer",
                    user_id=user_id,
                    session_id=session.id,
                )
            except Exception:
                logger.warning(
                    "Could not delete agent session for fragment %s", fragment_id, exc_info=True
                )
        memory_db_var.reset(mem_db_token)
        memory_user_var.reset(mem_user_token)
        producer_db_var.reset(prod_db_token)
        producer_user_var.reset(prod_user_token)
