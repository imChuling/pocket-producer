"""Bounded audio validation using the already-spooled upload."""
import asyncio
import atexit
import subprocess
import tempfile
import threading
from pathlib import Path

from fastapi import HTTPException

from ..deps import ALLOWED_AUDIO_CONTENT_TYPES, MAX_AUDIO_BYTES, MAX_AUDIO_DURATION_SEC

_decoder_lock = threading.Lock()
_decoder = None
_claimed = False
_RATE = 8000


def _command(path=None):
    # Stream WebM from stdin. Other accepted formats may need a seekable file.
    source = (
        ["-protocol_whitelist", "pipe", "-f", "matroska", "-i", "pipe:0"]
        if path is None else
        ["-protocol_whitelist", "file",
         "-format_whitelist", "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,ogg,wav,mp3,aac", "-i", path]
    )
    cap = (MAX_AUDIO_DURATION_SEC + 1) * _RATE
    return ["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-threads", "1", *source,
            "-map", "0:a:0", "-ac", "1", "-filter_threads", "1",
            "-af", f"aresample={_RATE},atrim=end_sample={cap}", "-f", "s16le", "pipe:1"]


def warm_decoder(*, startup=False):
    """Start a single-use FFmpeg reader before the first WebM arrives."""
    global _decoder
    with _decoder_lock:
        if _decoder is None and not (startup and _claimed):
            _decoder = subprocess.Popen(
                _command(), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            )


def prime_webm():
    # A request may have won the race while this worker was being scheduled.
    warm_decoder(startup=True)


def warm_soundfile():
    import soundfile
    soundfile.available_formats()


def _claim_decoder(*, shutdown=False):
    global _decoder, _claimed
    with _decoder_lock:
        _claimed = not shutdown
        process, _decoder = _decoder, None
    return process


@atexit.register
def close_decoder():
    process = _claim_decoder(shutdown=True)
    if process:
        with process:
            process.kill()


def _ffmpeg_duration(path=None, *, webm=None):
    # No process handles two recordings. Concurrent saves and cold misses use
    # the identical one-shot command, with the same sample limit and timeout.
    process = _claim_decoder() if webm is not None else None
    try:
        if process is not None:
            with process:
                if process.poll() is None:
                    try:
                        output, _ = process.communicate(webm, timeout=15)
                    except BaseException:
                        process.kill()
                        raise
                    if process.returncode:
                        raise subprocess.CalledProcessError(process.returncode, process.args)
                    return len(output) / (2 * _RATE)
        result = subprocess.run(
            _command(path), input=webm, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            check=True, timeout=15,
        )
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
        raise HTTPException(status_code=400, detail="Cannot decode audio") from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=503, detail="Audio decoder unavailable") from exc
    return len(result.stdout) / (2 * _RATE)


def _decoded_duration(stream, filename):
    """Fast paths use the actual bytes, independent of extension and MIME."""
    if stream.read(4) == b"\x1aE\xdf\xa3":
        stream.seek(0)
        return _ffmpeg_duration(webm=stream.read(MAX_AUDIO_BYTES))

    import soundfile

    stream.seek(0)
    try:
        with soundfile.SoundFile(stream) as audio:
            frames = 0
            block = max(1, 65536 // audio.channels)
            while frames <= MAX_AUDIO_DURATION_SEC * audio.samplerate:
                data = audio.buffer_read(block, dtype="int16")
                if not data:
                    break
                frames += len(data) // (2 * audio.channels)
            return frames / audio.samplerate
    except soundfile.LibsndfileError:
        # Some containers (notably MP4 with a trailing index) need a seekable file.
        suffix = Path(filename or "upload").suffix[:12]
        stream.seek(0)
        with tempfile.NamedTemporaryFile(suffix=suffix) as tmp:
            while chunk := stream.read(1024 * 1024):
                tmp.write(chunk)
            tmp.flush()
            return _ffmpeg_duration(tmp.name)


def check_upload_type(content_type: str | None) -> None:
    base_type = content_type.split(";")[0].strip() if content_type else None
    if base_type and base_type not in ALLOWED_AUDIO_CONTENT_TYPES:
        raise HTTPException(status_code=415, detail=f"Unsupported audio type: {content_type}")


def inspect_upload_sync(file_obj, filename: str | None, content_type: str | None) -> dict:
    check_upload_type(content_type)
    try:
        total = file_obj.seek(0, 2)
        if total > MAX_AUDIO_BYTES:
            raise HTTPException(
                status_code=413,
                detail=f"Audio file must be {MAX_AUDIO_BYTES // (1024 * 1024)} MB or smaller",
            )
        if total == 0:
            raise HTTPException(status_code=400, detail="Audio file is empty")
        file_obj.seek(0)
        duration = _decoded_duration(file_obj, filename)
        if duration <= 0:
            raise HTTPException(status_code=400, detail="Audio has no decodable frames")
        if duration > MAX_AUDIO_DURATION_SEC:
            raise HTTPException(
                status_code=413,
                detail=f"Audio must be {MAX_AUDIO_DURATION_SEC // 60} minutes or shorter",
            )
        return {"size_bytes": total, "duration_sec": round(duration, 2)}
    finally:
        file_obj.seek(0)


async def validate_audio_upload(file) -> dict:
    return await asyncio.to_thread(
        inspect_upload_sync, file.file, file.filename, file.content_type,
    )
