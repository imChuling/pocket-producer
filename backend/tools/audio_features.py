import asyncio
import os
import tempfile
from typing import Any
from urllib.parse import urlparse

import requests

_MAX_DOWNLOAD_BYTES = 50 * 1024 * 1024

_ALLOWED_AUDIO_HOSTS = frozenset({
    "cdn.audiotool.com",
    "api.audiotool.com",
    "storage.googleapis.com",
})


def _validate_audio_url(url: str) -> None:
    parsed = urlparse(url)
    if parsed.scheme != "https":
        raise ValueError(f"Only HTTPS audio URLs are accepted, got {parsed.scheme!r}")
    if parsed.hostname not in _ALLOWED_AUDIO_HOSTS:
        raise ValueError(f"Audio host {parsed.hostname!r} is not in the allowlist")


def _extract_sync(audio_url: str) -> dict[str, Any]:
    audio_service_url = os.environ.get("AUDIO_SERVICE_URL")
    if audio_service_url:
        response = requests.post(
            f"{audio_service_url}/extract",
            json={"audio_url": audio_url},
            timeout=60,
        )
        response.raise_for_status()
        return response.json()

    import librosa
    import numpy as np

    # The temp file lives on Cloud Run's memory-backed disk, so it is deleted
    # on every path, including a download that fails halfway.
    tmp_path = ""
    try:
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
            tmp_path = tmp.name
            if audio_url.startswith("gs://"):
                parts = audio_url.replace("gs://", "").split("/", 1)
                bucket_name, blob_name = parts[0], parts[1]
                from api._clients import get_gcs_client
                get_gcs_client().bucket(bucket_name).blob(blob_name).download_to_filename(tmp.name)
            else:
                _validate_audio_url(audio_url)
                with requests.get(audio_url, timeout=30, stream=True) as r:
                    r.raise_for_status()
                    total = 0
                    for chunk in r.iter_content(chunk_size=1024 * 1024):
                        total += len(chunk)
                        if total > _MAX_DOWNLOAD_BYTES:
                            raise ValueError("Remote audio exceeds 50 MB download cap")
                        tmp.write(chunk)
            tmp.flush()

        y, sr = librosa.load(tmp_path, sr=22050, mono=True)
    finally:
        if tmp_path:
            try:
                os.unlink(tmp_path)
            except FileNotFoundError:
                pass

    duration = float(librosa.get_duration(y=y, sr=sr))

    # Core features
    tempo_raw, beat_frames = librosa.beat.beat_track(y=y, sr=sr)
    tempo = float(np.mean(tempo_raw))
    chroma = librosa.feature.chroma_cqt(y=y, sr=sr)
    key_index = int(chroma.mean(axis=1).argmax())
    keys = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]

    pitches, magnitudes = librosa.piptrack(y=y, sr=sr)
    active = pitches[magnitudes > np.max(magnitudes) * 0.1]
    pitch_range = (
        [float(np.min(active)), float(np.max(active))] if len(active) > 0 else [0.0, 0.0]
    )

    # Texture and dynamics

    # RMS energy curve in equal bins: one bin per 5 s of audio, capped at 4.
    # It gives Gemini the dynamic arc (e.g. build-up → drop).
    rms = librosa.feature.rms(y=y)[0]
    rms_mean = round(float(np.mean(rms)), 4)
    n_bins = min(4, max(1, int(duration // 5)))
    if n_bins > 1 and len(rms) >= n_bins:
        bin_size = len(rms) // n_bins
        energy_curve = [
            round(float(np.mean(rms[i * bin_size : (i + 1) * bin_size])), 4)
            for i in range(n_bins)
        ]
    else:
        energy_curve = [rms_mean]

    # Spectral centroid in Hz: tonal brightness (low = warm/dark, high = bright/harsh).
    centroid = librosa.feature.spectral_centroid(y=y, sr=sr)[0]
    centroid_mean = round(float(np.mean(centroid)), 1)

    # Onset density: note attacks per second (sparse vs dense texture).
    onsets = librosa.onset.onset_detect(y=y, sr=sr, units="time")
    onset_density = round(len(onsets) / max(duration, 0.1), 2)

    # Mode estimate, so Gemini can check key quality: correlate the mean
    # chroma, rotated to the estimated tonic, with each scale's pitch classes.
    major_profile = np.array([1, 0, 1, 0, 1, 1, 0, 1, 0, 1, 0, 1])  # major scale
    minor_profile = np.array([1, 0, 1, 1, 0, 1, 0, 1, 1, 0, 1, 0])  # natural minor
    chroma_mean = chroma.mean(axis=1)
    major_corr = float(np.corrcoef(np.roll(chroma_mean, -key_index), major_profile)[0, 1])
    minor_corr = float(np.corrcoef(np.roll(chroma_mean, -key_index), minor_profile)[0, 1])
    estimated_mode = "major" if major_corr > minor_corr else "minor"

    # Style discriminators

    # Rhythm complexity: standard deviation of inter-onset intervals, in seconds.
    # - high: irregular timing (math-rock, jazz)
    # - medium: shuffle or swing (blues, soul)
    # - low: steady pulse (four-on-floor, punk)
    if len(onsets) >= 3:
        ioi = np.diff(onsets)
        rhythm_complexity = round(float(np.std(ioi)), 4)
    else:
        rhythm_complexity = 0.0

    # Spectral flatness: 0 = pure tone, 1 = white noise.
    # - high (> 0.1): shoegaze wall-of-sound, ambient drones, noise textures
    # - low (< 0.02): clean guitar, piano, vocals in front
    # - read with energy: high flatness + high energy = shoegaze,
    #   high flatness + low energy = ambient
    spec_flat = librosa.feature.spectral_flatness(y=y)[0]
    spectral_flatness = round(float(np.mean(spec_flat)), 4)

    # Dynamic range: ratio of 90th to 10th percentile RMS.
    # - high (> 4): large swings (post-rock, classical, acoustic ballad with a climax)
    # - medium (2-4): normal pop/rock dynamics
    # - low (< 2): compressed, consistent loudness (punk, metal, trap, lo-fi)
    if len(rms) >= 10:
        p90 = float(np.percentile(rms, 90))
        p10 = float(np.percentile(rms, 10))
        dynamic_range = round(p90 / max(p10, 1e-6), 2)
    else:
        dynamic_range = 1.0

    return {
        # Core
        "bpm": round(float(tempo), 1),
        "estimated_key": keys[key_index],
        "estimated_mode": estimated_mode,
        "duration_sec": round(duration, 2),
        "pitch_range": pitch_range,
        # Texture and dynamics
        "energy_mean": rms_mean,
        "energy_curve": energy_curve,
        "brightness": centroid_mean,
        "onset_density": onset_density,
        # Style discriminators
        "rhythm_complexity": rhythm_complexity,
        "spectral_flatness": spectral_flatness,
        "dynamic_range": dynamic_range,
    }


async def extract_audio_features(audio_url: str) -> dict[str, Any]:
    """Audio features for a gs:// or allowlisted HTTPS URL, computed in a thread.

    Returns tempo, key and mode estimates, duration, pitch range, and the
    energy, texture and style descriptors. Uses the service at
    AUDIO_SERVICE_URL when set, and in-process librosa otherwise.
    """
    return await asyncio.to_thread(_extract_sync, audio_url)
