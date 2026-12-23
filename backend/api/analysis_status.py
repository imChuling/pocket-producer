"""Detect a fragment whose analysis stopped without reporting a result.

Analysis runs in the background after the request returns. If the instance
stops first, nothing marks the fragment as failed and it would show as
processing forever.

STALLED_AFTER is 20 minutes: an upload can wait up to 15 minutes for a
pipeline slot (PIPELINE_QUEUE_SECONDS in api/main.py) and the analysis
itself takes a few minutes.
"""

from datetime import UTC, datetime, timedelta

STALLED_AFTER = timedelta(minutes=20)


def analysis_stalled(fragment: dict, now: datetime) -> bool:
    if fragment.get("status") != "processing":
        return False
    if fragment.get("pipeline_step") in ("done", "error"):
        return False
    return _expired(fragment, now)


def grouping_pending(fragment: dict, now: datetime) -> bool:
    return bool(
        fragment.get("status") == "ready" and fragment.get("grouping_pending")
        and not _expired(fragment, now)
    )


def _expired(fragment: dict, now: datetime) -> bool:
    started = fragment.get("analysis_started_at") or fragment.get("created_at")
    if not isinstance(started, datetime):
        return False
    if started.tzinfo is None:
        started = started.replace(tzinfo=UTC)
    return now - started > STALLED_AFTER
