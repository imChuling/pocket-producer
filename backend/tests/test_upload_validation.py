import io
import shutil
import subprocess
import sys
import wave

import pytest
from fastapi import HTTPException

from api.pipeline.validation import inspect_upload_sync


def pcm(seconds):
    stream = io.BytesIO()
    with wave.open(stream, "wb") as wav:
        wav.setparams((2, 2, 8000, 0, "NONE", "NONE"))
        wav.writeframes(b"\x01\x00" * (8000 * seconds * 2))
    stream.seek(0)
    return stream


def test_first_save_skips_analysis_imports_and_rewinds(monkeypatch):
    monkeypatch.setitem(sys.modules, "librosa", None)
    stream = pcm(2)
    result = inspect_upload_sync(stream, "recording.wav", "audio/wav")
    assert result == {"duration_sec": 2.0, "size_bytes": len(stream.getvalue())}
    assert stream.tell() == 0


def test_limit_uses_decoded_samples_not_mime_or_extension(monkeypatch):
    monkeypatch.setattr("api.pipeline.validation.MAX_AUDIO_DURATION_SEC", 1)
    stream = pcm(2)
    with pytest.raises(HTTPException) as caught:
        inspect_upload_sync(stream, "recording.webm", "audio/webm")
    assert caught.value.status_code == 413 and stream.tell() == 0


def test_corrupt_file_returns_client_error():
    stream = io.BytesIO(b"invalid file contents")
    with pytest.raises(HTTPException) as caught:
        inspect_upload_sync(stream, "recording.wav", "audio/wav")
    assert caught.value.status_code == 400 and stream.tell() == 0


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs the runtime codec")
def test_webm_without_duration_header(monkeypatch):
    monkeypatch.setitem(sys.modules, "librosa", None)
    data = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", "pipe:0", "-ar", "48000", "-c:a", "opus",
         "-strict", "experimental", "-f", "webm", "pipe:1"],
        input=pcm(2).read(), stdout=subprocess.PIPE, check=True,
    ).stdout
    result = inspect_upload_sync(io.BytesIO(data), "recording.webm", "audio/webm;codecs=opus")
    assert result["duration_sec"] == pytest.approx(2, abs=0.02)

@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs the runtime codec")
def test_cold_format_paths_use_no_second_temporary_file(monkeypatch):
    from api.pipeline import validation

    def forbidden(*args, **kwargs):
        raise AssertionError("unexpected disk copy")

    monkeypatch.setattr(validation.tempfile, "NamedTemporaryFile", forbidden)
    validation.warm_decoder()
    assert inspect_upload_sync(pcm(1), "x.webm", "audio/webm")["duration_sec"] == 1
    clip = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", "pipe:0", "-ar", "48000", "-c:a", "opus",
         "-strict", "experimental", "-f", "webm", "pipe:1"],
        input=pcm(2).read(), stdout=subprocess.PIPE, check=True,
    ).stdout
    stream = io.BytesIO(clip)
    result = inspect_upload_sync(stream, "x.wav", "audio/wav")
    assert result["duration_sec"] == pytest.approx(2, abs=.02)
    assert stream.tell() == 0
    monkeypatch.setattr(validation, "MAX_AUDIO_DURATION_SEC", 1)
    with pytest.raises(HTTPException) as denied:
        inspect_upload_sync(stream, "x.wav", "audio/wav")
    assert denied.value.status_code == 413 and stream.tell() == 0


def test_reject_bad_container_and_oversized_input_before_fallback(monkeypatch):
    from api.pipeline import validation

    with pytest.raises(HTTPException) as bad:
        inspect_upload_sync(io.BytesIO(b"\x1aE\xdf\xa3junk"), "x.webm", "audio/webm")
    assert bad.value.status_code == 400
    monkeypatch.setattr(validation, "MAX_AUDIO_BYTES", 100)
    with pytest.raises(HTTPException) as large:
        inspect_upload_sync(pcm(1), "x.wav", "audio/wav")
    assert large.value.status_code == 413
