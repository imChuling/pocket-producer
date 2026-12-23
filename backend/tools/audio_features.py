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

    from tools.analysis_startup import gate

    gate.wait_features()
    import librosa

    if audio_url.startswith("gs://"):
        from tools.recording import Recording

        return _measure(Recording(audio_url).samples(22050), 22050)

    # The temp file lives on Cloud Run's memory-backed disk, so it is deleted
    # on every path, including a download that fails halfway.
    tmp_path = ""
    try:
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
            tmp_path = tmp.name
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

    return _measure(y, sr)


def _periodic_accents(envelope, fps, bpm):
    """Check an independent onset-strength curve, including competing ternary accents."""
    import numpy as np

    x = np.asarray(envelope, dtype=float)
    x = x - x.mean()
    energy = float(x @ x)
    if not np.isfinite(energy) or energy <= 1e-10:
        return False

    def peak(lag):
        # Adjacent bins account for hop quantization. Bound the work even
        # when the beat tracker returns an exceptionally slow tempo.
        center = round(lag)
        radius = min(4, max(1, round(.05 * lag)))
        return max((float(x[:-i] @ x[i:]) / energy
                    for i in range(max(1, center-radius), min(len(x), center+radius+1))), default=0)

    period = 60 * fps / bpm
    beat = peak(period)
    # A rapid grid can be subdivisions of a slower beat. Require six
    # cycles at half time and stronger accents before displaying it.
    if bpm >= 150 and (len(x) < 12 * period or beat < .30):
        return False
    if beat < .20:
        return False
    # Subdivisions can be louder than the beat. Withhold a weak grid
    # when 3:2 accents rival it and there is no strong two-beat pattern.
    if max(beat, peak(2 * period), peak(period / 2)) < .5:
        rival = max(peak(period * ratio) for ratio in (2/3, 3/2, 4/3, 3/4))
        if rival >= max(.30, .85 * beat):
            return False
    return True


def rhythm_evidence(tempo, onsets, beats, envelope=None, fps=None):
    """Compare tracked beats with attacks, without assuming one attack per beat.

    Confidence describes grid support, not a calibrated probability of meter.
    Onsets and beats are seconds relative to the same recording.
    """
    import numpy as np

    from tools.pulse import (
        accented_subdivision,
        changing_accents,
        grid_warning,
        stable_subdivisions,
        varying_spacing,
    )

    tracker = round(float(tempo), 1) if np.isfinite(tempo) and tempo > 0 else None
    result = {"tracker_bpm": tracker, "pulse_bpm": None, "confidence": "low"}
    if len(onsets) < 5:
        return result
    times = np.asarray(onsets, dtype=float)
    gaps = np.diff(times)
    period = float(np.median(gaps))
    if period <= 0 or not np.isfinite(period):
        return result
    if varying_spacing(gaps) or changing_accents(envelope, fps):
        return {**result, "reason": "timing_varies"}
    # Allow for frame quantization at 22.05 kHz, but reject erratic attacks.
    if np.mean(np.abs(gaps - period) <= max(.045, .10 * period)) >= .85:
        # Use the full span to avoid rounding every gap to one hop. Isolated
        # missed attacks must not turn a regular train into a different rate.
        regular = gaps[np.abs(gaps - period) <= max(.045, .10 * period)]
        pulse = 60 / float(regular.mean())
        if 30 <= pulse <= 360:
            result["pulse_bpm"] = round(pulse, 1)
            if tracker and abs(pulse - tracker) > .08 * tracker:
                subdivision = accented_subdivision(times, beats, envelope, fps, tracker, pulse)
                if subdivision:
                    return {**result, "confidence": "medium", "subdivision": subdivision}
                return {**result, "confidence": "ambiguous"}
    if not tracker or len(beats) < 4:
        return result
    # Uneven subdivisions can still support a beat. Check nearby onsets
    # directly without allocating a beats-by-onsets matrix for a long take.
    beats = np.asarray(beats, dtype=float)
    idx = np.searchsorted(times, beats)
    left = times[np.maximum(0, idx - 1)]
    right = times[np.minimum(len(times) - 1, idx)]
    near = np.minimum(np.abs(beats - left), np.abs(beats - right))
    support = np.mean(near <= min(.09, .16 * 60 / tracker))
    if not result["pulse_bpm"]:
        warning = grid_warning(beats, times, near, 60 / tracker)
        if warning:
            return {**result, "reason": warning}
    if (tracker >= 160 and not result["pulse_bpm"] and len(beats) >= 10
            and support >= .7 and envelope is not None
            and _periodic_accents(envelope, fps, tracker)):
        # Rapid subdivisions often fit two plausible levels. Keep the
        # alternative visible without silently halving the tracked tempo.
        return {**result, "reason": "possible_half_time", "alternate_bpm": round(tracker / 2, 1)}
    if len(beats) >= 8 and support >= .85 and result["pulse_bpm"]:
        result["confidence"] = "high"
    elif support >= .7 and (result["pulse_bpm"] or len(beats) >= 6):
        if result["pulse_bpm"] or envelope is None or _periodic_accents(envelope, fps, tracker):
            result["confidence"] = "medium"
    if (result["confidence"] == "low" and not result["pulse_bpm"] and len(beats) >= 8
            and stable_subdivisions(envelope, fps, tracker)):
        return {**result, "confidence": "medium", "reason": "steady_subdivisions"}
    return result


def _measure(y, sr: int) -> dict[str, Any]:
    import librosa
    import numpy as np

    duration = float(librosa.get_duration(y=y, sr=sr))

    # Core features
    tempo_raw, beat_frames = librosa.beat.beat_track(y=y, sr=sr)
    tempo = float(np.mean(tempo_raw))
    chroma = librosa.feature.chroma_cqt(y=y, sr=sr)
    from tools.music_evidence import tonal_estimate

    estimated_key, estimated_mode = tonal_estimate(chroma)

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
    strength = librosa.onset.onset_strength(y=y, sr=sr)
    onsets = librosa.onset.onset_detect(onset_envelope=strength, sr=sr, units="time")
    rhythm = rhythm_evidence(tempo, onsets, librosa.frames_to_time(beat_frames, sr=sr),
                             strength, sr / 512)
    from tools.library_review import section_evidence

    sections = section_evidence(strength, sr / 512, rhythm["tracker_bpm"])
    if rhythm["confidence"] == "low" and "reason" in rhythm:
        sections.pop("reason", None)
    rhythm.update(sections)
    onset_density = round(len(onsets) / max(duration, 0.1), 2)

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
        "rhythm": rhythm,
        "bpm": rhythm["tracker_bpm"] if rhythm["confidence"] in {"high", "medium"} else None,
        "estimated_key": estimated_key,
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


def warm_features():
    """Run the real tempo, pitch and beat paths without any user data."""
    import numpy as np

    from ranking.ingest import beat_frames_record, chroma_record

    t = np.arange(3 * 22050) / 22050
    y = (np.sin(440 * np.pi * t) * np.exp(-5 * (t % .5))).astype(np.float32)
    _measure(y, 22050)
    beat_frames_record(y, 22050)
    chroma_record(y, 22050, "warmup")


async def extract_audio_features(audio_url: str, recording=None) -> dict[str, Any]:
    """Audio features for a gs:// or allowlisted HTTPS URL, computed in a thread.

    Returns tempo, key and mode estimates, duration, pitch range, and the
    energy, texture and style descriptors. Uses the service at
    AUDIO_SERVICE_URL when set, and in-process librosa otherwise.
    """
    if recording is not None and not os.environ.get("AUDIO_SERVICE_URL"):
        def measure():
            from tools.analysis_startup import gate

            samples = recording.samples(22050)
            gate.wait_features()
            return _measure(samples, 22050)

        return await asyncio.to_thread(measure)
    return await asyncio.to_thread(_extract_sync, audio_url)
