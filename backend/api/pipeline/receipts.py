"""Durable receipts for microphone uploads. MongoDB _id arbitrates across instances."""

import hashlib
import logging
import os
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

from bson import ObjectId
from fastapi import HTTPException
from pymongo.errors import DuplicateKeyError

from .validation import MAX_AUDIO_BYTES, check_upload_type, inspect_upload_sync

logger = logging.getLogger(__name__)


def _key(user_id, take_id):
    return f"{user_id}:{take_id}"


def _state(db, receipt):
    # A worker can exit between inserting the fragment and marking the receipt
    # saved. Check for the fragment first, even if its analysis is incomplete.
    if not receipt:
        return {"state": "missing"}
    oid = receipt["fragment_id"]
    doc = db["fragments"].find_one({"_id": oid, "user_id": receipt["user_id"]}, {"status": 1})
    if doc:
        return {"state": "saved", "fragment_id": str(oid), "status": doc["status"]}
    if receipt.get("saved"):
        return {"state": "deleted"}
    return {"state": "saving" if receipt["until"] > time.time() else "retry"}


def take_status(db, user_id, take_id):
    receipt = db["capture_receipts"].find_one({"_id": _key(user_id, take_id), "user_id": user_id})
    return _state(db, receipt)


def _claim(db, user_id, take_id, digest, suffix):
    receipts = db["capture_receipts"]
    key = _key(user_id, take_id)
    oid = ObjectId()
    # The lease owner identifies one write attempt. A retry keeps the take ID
    # and fragment ID but replaces this token to fence out the old writer.
    owner = uuid.uuid4().hex
    lease = {"owner": owner, "until": time.time() + 90}
    record = {
        "_id": key, "user_id": user_id, "fragment_id": oid, "digest": digest,
        "audio_url": f"gs://{os.environ['GCS_BUCKET']}/{user_id}/{oid}-recording{suffix}",
        **lease,
    }
    try:
        receipts.insert_one(record)
        return record, None
    except DuplicateKeyError:
        previous = receipts.find_one({"_id": key, "user_id": user_id})
    if not previous or previous["digest"] != digest:
        raise HTTPException(409, "Recording ID already bound to different audio")
    status = _state(db, previous)
    if status["state"] == "saved":
        return previous, status
    if status["state"] == "deleted":
        raise HTTPException(410, "This recording was deleted")
    if status["state"] == "retry":
        # Only one caller may take over an abandoned or failed upload.
        changed = receipts.update_one(
            {"_id": key, "owner": previous["owner"], "saved": {"$ne": True}},
            {"$set": lease},
        )
        if changed.matched_count:
            return {**previous, **lease}, None
    raise HTTPException(409, "Recording is still saving", headers={"Retry-After": "2"})


def save_take(db, user_id, take_id, file, charge):
    """Return (receipt, new fragment). Only the insertion winner schedules analysis."""
    from google.api_core.exceptions import PreconditionFailed

    from api._clients import get_gcs_client

    started = time.monotonic()
    check_upload_type(file.content_type)
    size = file.file.seek(0, 2)
    file.file.seek(0)
    if not size or size > MAX_AUDIO_BYTES:
        raise HTTPException(413 if size else 400, "Invalid audio size")
    digest = hashlib.file_digest(file.file, "sha256").hexdigest()
    file.file.seek(0)
    suffix = Path(file.filename or "recording.webm").suffix.lower()
    if suffix not in {".wav", ".m4a", ".mp4", ".ogg", ".webm", ".mp3", ".flac"}:
        suffix = ".webm"
    record, replay = _claim(db, user_id, take_id, digest, suffix)
    claimed = time.monotonic()
    if replay:
        logger.info("Capture replay=%.3fs", claimed - started)
        return replay, None
    receipts = db["capture_receipts"]
    selector = {"_id": record["_id"], "owner": record["owner"]}
    oid = record["fragment_id"]
    try:
        meta = inspect_upload_sync(file.file, file.filename, file.content_type)
        validated = time.monotonic()
        if not record.get("charged"):
            charge(db, user_id, "ingest")
            receipts.update_one(selector, {"$set": {"charged": True}})
        bucket, name = record["audio_url"][5:].split("/", 1)
        blob = get_gcs_client().bucket(bucket).blob(name)
        blob.metadata = {"capture_sha256": digest}
        try:
            # The path uses the server-assigned ObjectId. A lost response
            # can safely replay only this receipt's original bytes.
            blob.upload_from_file(file.file, content_type=file.content_type, if_generation_match=0)
        except PreconditionFailed:
            blob.reload()
            if (blob.metadata or {}).get("capture_sha256") != digest:
                raise HTTPException(409, "Stored recording does not match this take") from None
        uploaded = time.monotonic()
        if not receipts.find_one(selector):
            raise HTTPException(409, "Recording save superseded")
        now = datetime.now(UTC)
        fragments = db["fragments"]
        number = fragments.count_documents({"user_id": user_id, "type": "audio"}) + 1
        doc = {
            "take_id": str(take_id),
            "_id": oid, "user_id": user_id, "type": "audio", "title": f"Audio fragment {number}",
            "text": None, "raw_text": None, "audio_url": record["audio_url"], "upload": meta,
            "prompt_injection_flag": False, "tags": [], "emotions": [], "themes": [],
            "status": "processing", "created_at": now, "analysis_started_at": now,
        }
        try:
            fragments.insert_one(doc)
        except DuplicateKeyError:
            existing = _state(db, record)
            if existing["state"] != "saved":
                raise
            return existing, None
    except Exception as exc:
        if isinstance(exc, HTTPException) and (exc.status_code == 429 or (
            exc.status_code in {400, 413} and not record.get("charged")
        )):
            receipts.delete_one(selector)
        else:
            receipts.update_one(selector, {"$set": {"until": 0}})
        if isinstance(exc, HTTPException):
            raise
        logger.warning("Recording save unconfirmed (%s)", type(exc).__name__)
        raise HTTPException(503, "Save unconfirmed. Retry this same take.") from exc
    try:
        receipts.update_one(selector, {"$set": {"saved": True}})
    except Exception:
        # The fragment itself acknowledges the write. Keep analysis running.
        logger.warning("Could not finalize capture receipt", exc_info=True)
    logger.info("Capture claim=%.3fs decode=%.3fs quota_upload=%.3fs commit=%.3fs",
                claimed - started, validated - claimed, uploaded - validated, time.monotonic() - uploaded)
    return {"state": "saved", "fragment_id": str(oid), "status": "processing"}, doc
