"""Background fragment processing: audio features, tagging, embedding, then grouping."""

import asyncio
import logging
import os

from bson import ObjectId

from tools.model_mode import model_first

from ..deps import get_db
from .grouping import memory_and_project
from .tagging import build_fallback_tags, tag_fragment_direct

logger = logging.getLogger(__name__)

_clap_tasks: set[asyncio.Task] = set()
_clap_by_fragment: dict[str, asyncio.Task] = {}


async def wait_for_clap(fragment_id: str, timeout: float) -> bool:
    """Wait for this fragment's audio encoding, if one is running in this process.

    Returns True when an encoding task finished within `timeout` seconds.
    Fusion grouping calls it because the encoding starts in parallel with
    tagging and may still be running when grouping begins.
    """
    task = _clap_by_fragment.get(fragment_id)
    if task is None:
        return False
    try:
        await asyncio.wait_for(asyncio.shield(task), timeout=timeout)
        return True
    except Exception:
        return False


def _spawn_clap_encoding(db, user_id: str, fragment_id: str, gcs_uri: str, recording) -> None:
    """Start CLAP encoding as a background task.

    New fragments become rank-ready without delaying the tagging pipeline.
    """

    async def _run():
        try:
            from ranking.ingest import encode_audio_representation

            outcome = await encode_audio_representation(db, user_id, fragment_id, gcs_uri, recording)
            logger.info("CLAP encoding for %s: %s", fragment_id, outcome)
        except Exception:
            logger.warning("CLAP encoding failed for %s", fragment_id, exc_info=True)

    task = asyncio.create_task(_run())
    _clap_tasks.add(task)
    _clap_by_fragment[fragment_id] = task

    def _forget(t: asyncio.Task) -> None:
        _clap_tasks.discard(t)
        if _clap_by_fragment.get(fragment_id) is t:
            del _clap_by_fragment[fragment_id]

    task.add_done_callback(_forget)


def save_analysis_fields(db, revision_query: dict, fields: dict) -> bool:
    """Save analysis results without overwriting fields the creator edited.

    Returns False when no fragment matches `revision_query` any more: a newer
    analysis took over, or the fragment was deleted. Retries when the
    creator's edited fields change between the read and the write.
    """
    fragments = db["fragments"]
    while (fragment := fragments.find_one(revision_query, {"user_edited_fields": 1})):
        edited = fragment.get("user_edited_fields")
        result = fragments.update_one(
            {**revision_query, "user_edited_fields": edited},
            {"$set": {k: v for k, v in fields.items() if k not in (edited or [])}},
        )
        if result.matched_count:
            return True
    return False


def _set_step(db, revision_query: dict, step: str):
    db["fragments"].update_one(revision_query, {"$set": {"pipeline_step": step}})


async def process_fragment_background(
    user_id: str, fragment_id: str, audio_url: str | None, text: str | None,
    revision: str | None = None, regroup: bool = False,
):
    """Analyze one fragment, then group it.

    - regroup=False (ingest): a fragment already in a project keeps it.
    - regroup=True (the refresh button): the agents decide its project again.
    """
    import time

    from tools.embedding import generate_embedding

    db = get_db()
    current = {"_id": ObjectId(fragment_id), "user_id": user_id, "analysis_revision": revision}
    t0 = time.monotonic()
    # Ranking needs the CLAP vector and chroma, not the LLM tags. That encoding
    # starts first, so a Gemini outage or quota error cannot leave a fragment
    # unrankable.
    recording = None
    evidence = None
    if audio_url and audio_url.startswith("gs://"):
        from tools.recording import Recording

        recording = Recording(audio_url)
        if os.environ.get("POCKET_ENABLE_CLAP") == "1":
            _spawn_clap_encoding(db, user_id, fragment_id, audio_url, recording)
    try:
        features_task = None
        features = None
        if audio_url:
            from tools.audio_features import extract_audio_features
            await asyncio.to_thread(_set_step, db, current, "Listening to your audio...")
            features_task = asyncio.create_task(extract_audio_features(audio_url, recording))
            # Native PCM is shared with both workers. Use the same small
            # measurement on hot and cold instances, before any embedding.
            if recording is not None:
                try:
                    evidence = await asyncio.wait_for(asyncio.to_thread(recording.evidence), 8)
                    logger.info("Pitch evidence ready after %.2fs", time.monotonic() - t0)
                except Exception as exc:
                    logger.warning("No pitch preview (%s)", type(exc).__name__)
            del recording

        async def finish_features():
            try:
                result = await features_task
                if result and evidence:
                    result = {**result, "pitch_evidence": evidence}
                    # A partial preview cannot veto the rest of a long take.
                    if (evidence["key_supported"] is False
                            and evidence["preview_sec"] >= evidence["duration_sec"]):
                        result.update(estimated_key=None, estimated_mode=None)
                logger.info("Audio features done in %.1fs", time.monotonic() - t0)
                return result
            except Exception as e:
                logger.warning("Audio features extraction failed: %s", e)
                return None

        if model_first() and audio_url:
            from .music_fits import finish_local_capture

            measured = await finish_features()
            await finish_local_capture(db, current, measured, text)
            return

        await asyncio.to_thread(_set_step, db, current, "Analyzing emotions and themes...")
        from tools.edit_context import user_edit_context

        tag_start = time.monotonic()
        tag_task = tag_fragment_direct(
            text=text or "",
            audio_features={"pitch_evidence": evidence} if evidence else None,
            audio_gcs_uri=audio_url,
            user_context=await asyncio.to_thread(user_edit_context, db, user_id, "tagging"),
        )

        embed_task = generate_embedding(text) if text and not model_first() else None

        if embed_task:
            tag_result, embedding = await asyncio.gather(tag_task, embed_task)
        else:
            tag_result = await tag_task
            embedding = None

        logger.info("Tag and initial embedding stage %.2fs (result=%s)", time.monotonic() - tag_start, "yes" if tag_result else "none")

        if model_first() and tag_result:
            # Text-only intake may summarize words, never infer audio facts
            # or choose a follow-up action. Audio already returned above.
            tag_result = {
                k: v for k, v in tag_result.items()
                if k in ("title", "tags", "themes", "style", "emotions")
            }
        if audio_url and tag_result:
            from tools.music_evidence import constrain

            tag_result = constrain(tag_result, evidence or {})

        # A successful Gemini result can be embedded while librosa finishes.
        # Failed tagging still needs the measurements before fallback tagging.
        pending_features = features_task is not None
        if pending_features and not tag_result:
            features = await finish_features()

        # Regrouping first takes the fragment out of its project, and can dissolve
        # that project. Only do it when the model is answering: if tagging failed,
        # the grouping agent is likely to fail too, and nothing would be rebuilt.
        model_answered = bool(tag_result)
        if not tag_result and features:
            logger.info("Gemini failed, building fallback tags from librosa features")
            tag_result = build_fallback_tags(features)

        transcript = None
        if tag_result and tag_result.get("transcript"):
            transcript = tag_result.pop("transcript")

        if not embedding and not model_first():
            await asyncio.to_thread(_set_step, db, current, "Building memory fingerprint...")
            embed_source = transcript
            if not embed_source and tag_result:
                tag_text_parts = []
                for k in ("emotions", "themes", "tags", "style"):
                    vals = tag_result.get(k, [])
                    if isinstance(vals, list) and vals:
                        tag_text_parts.extend(vals)
                if tag_result.get("suggestion"):
                    tag_text_parts.append(tag_result["suggestion"])
                embed_source = " ".join(tag_text_parts) if tag_text_parts else None

            if embed_source:
                try:
                    embedding = await generate_embedding(embed_source)
                    logger.info("Generated embedding from %s for %s",
                                "transcript" if transcript else "tags", fragment_id)
                except Exception:
                    logger.warning("Embedding generation failed for %s", fragment_id)

        if pending_features and model_answered:
            features = await finish_features()

        final_update: dict = {
            "status": "ready",
            # Ranking and playback can start before the project link exists.
            "grouping_pending": bool(embedding),
            "tags": [],
            "emotions": [],
            "themes": [],
            "style": [],
            "key": None,
            "bpm": None,
            "suggestion": None,
            "structure_hint": None,
            "potential": None,
            "transcript": None,
        }
        if audio_url:
            # Clear stale role evidence even if reanalysis fell back to measurements.
            final_update["detected_part"] = (tag_result or {}).get("detected_part")
        if transcript or (audio_url and model_answered and not text):
            # A clean instrumental reanalysis must retire an old generated
            # transcript. Preserve typed text and user-edited fields.
            final_update["raw_text"] = transcript
        if text:
            final_update["text"] = text
        if features:
            final_update["audio_features"] = features
        if embedding:
            final_update["embedding"] = embedding
        if tag_result:
            for key in ("tags", "emotions", "themes", "style"):
                if key in tag_result and isinstance(tag_result[key], list):
                    final_update[key] = tag_result[key]
            for key in ("key", "bpm", "suggestion", "structure_hint", "potential"):
                if tag_result.get(key):
                    final_update[key] = tag_result[key]
        if features:
            if features.get("bpm"):
                final_update["bpm"] = features["bpm"]
            # Match the edit path. Measured tempo and key are estimates,
            # but should not change with the wording of Gemini's response.
            if features.get("estimated_key"):
                mode = features.get("estimated_mode", "")
                fkey = features["estimated_key"]
                final_update["key"] = f"{fkey}m" if mode == "minor" else fkey

        if not await asyncio.to_thread(save_analysis_fields, db, current, final_update):
            return

        ai_title = (tag_result or {}).get("title")
        if isinstance(ai_title, str) and 0 < len(ai_title.strip()) <= 80:
            await asyncio.to_thread(
                db["fragments"].update_one,
                {
                    **current,
                    "$or": [
                        {"title": None},
                        {"title": {"$regex": r"^Audio fragment \d+$"}},
                    ],
                },
                {"$set": {"title": ai_title.strip()}},
            )

        logger.info("Fragment tagged in %.2fs", time.monotonic() - t0)

        if embedding:
            await asyncio.to_thread(_set_step, db, current, "Searching memory for connections...")

            def _project_now():
                doc = db["fragments"].find_one(
                    {"_id": ObjectId(fragment_id), "user_id": user_id}, {"project_id": 1},
                )
                return (doc or {}).get("project_id")

            starting_project = await asyncio.to_thread(_project_now)
            for _retry in range(3):
                # A failed attempt restores the starting project, so a retry
                # regroups again; one that placed the fragment elsewhere stands.
                moved = _retry > 0 and await asyncio.to_thread(_project_now) != starting_project
                try:
                    await memory_and_project(
                        db, user_id, fragment_id, embedding, t0,
                        skip_if_grouped=not (regroup and model_answered) or moved,
                    )
                    break
                except Exception as exc:
                    is_rate_limit = "429" in str(exc) or "RESOURCE_EXHAUSTED" in str(exc)
                    if _retry < 2:
                        delay = (10 if is_rate_limit else 2) * (_retry + 1)
                        logger.warning(
                            "Memory/project phase failed for %s (%s), retry %d in %ds...",
                            fragment_id, "rate-limited" if is_rate_limit else "error", _retry + 1, delay,
                        )
                        await asyncio.sleep(delay)
                    else:
                        logger.exception("Memory/project phase failed for %s after 3 attempts", fragment_id)

        await asyncio.to_thread(
            db["fragments"].update_one, current, {"$set": {"pipeline_step": "done", "grouping_pending": False}},
        )

    except Exception:
        logger.exception("Processing failed for fragment %s", fragment_id)
        frag_check = await asyncio.to_thread(
            db["fragments"].find_one, current,
            {"tags": 1, "emotions": 1, "status": 1},
        )
        has_data = frag_check and (frag_check.get("tags") or frag_check.get("emotions"))
        await asyncio.to_thread(
            db["fragments"].update_one, current,
            {"$set": {
                "status": "ready" if has_data else "error",
                "grouping_pending": False,
                "pipeline_step": "done" if has_data else "error",
            }},
        )
