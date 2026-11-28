"""Chroma-based harmonic compatibility probe.

Computes 12-dimensional chroma profiles from audio and scores harmonic fit
as the best cosine over all 12 transpositions. Two profiles match when their
pitch-class distributions align after the best transposition, which captures
key compatibility without explicit key detection.
"""

import numpy as np

CHROMA_BINS = 12
SEMITONE_NAMES = [
    "C", "C♯", "D", "D♯", "E", "F",
    "F♯", "G", "G♯", "A", "A♯", "B",
]


# Input cap applied before analysis.
# - A mean chroma profile stabilizes well within a minute of audio.
# - The CQT on a 5-minute upload peaks near 800 MB.
CHROMA_MAX_SECONDS = 60.0


def chroma_from_audio(
    waveform: np.ndarray,
    sample_rate: int = 22050,
    max_seconds: float = CHROMA_MAX_SECONDS,
) -> list[float]:
    """12-dim L2-normalized mean chroma of the first `max_seconds` of a waveform.

    - Uses CQT chroma for better frequency resolution at low pitches (bass
      loops, kick patterns with tonal content).
    - Returns zeros for empty or silent input.
    """
    import librosa

    mono = np.asarray(waveform, dtype=np.float32).reshape(-1)
    if mono.size == 0:
        return [0.0] * CHROMA_BINS
    mono = mono[: int(max_seconds * sample_rate)]

    chroma = librosa.feature.chroma_cqt(y=mono, sr=sample_rate)
    mean_chroma = chroma.mean(axis=1)

    norm = np.linalg.norm(mean_chroma)
    if norm < 1e-10:
        return [0.0] * CHROMA_BINS
    return (mean_chroma / norm).tolist()


def transpose_invariant_score(
    session_chroma: list[float],
    candidate_chroma: list[float],
) -> tuple[float, int]:
    """Best harmonic fit over all 12 transpositions, as (score, shift).

    - score is in [0, 1]: cosine mapped from [-1, 1]. An all-zero profile on
      either side gives (0.0, 0).
    - shift is the number of semitones to transpose the candidate UP to best
      match the session.
    """
    s = np.asarray(session_chroma, dtype=np.float64)
    c = np.asarray(candidate_chroma, dtype=np.float64)

    s_norm = np.linalg.norm(s)
    c_norm = np.linalg.norm(c)
    if s_norm < 1e-10 or c_norm < 1e-10:
        return 0.0, 0

    s = s / s_norm
    c = c / c_norm

    best_score = -2.0
    best_shift = 0
    for shift in range(CHROMA_BINS):
        rolled = np.roll(c, shift)
        cosine = float(s @ rolled)
        if cosine > best_score:
            best_score = cosine
            best_shift = shift

    score = round((best_score + 1.0) / 2.0, 6)
    return score, best_shift


def session_chroma(region_chromas: list[list[float]]) -> list[float]:
    """Session profile: the L2-normalized mean of the per-region chroma vectors."""
    if not region_chromas:
        return [0.0] * CHROMA_BINS
    stacked = np.asarray(region_chromas, dtype=np.float64)
    mean = stacked.mean(axis=0)
    norm = np.linalg.norm(mean)
    if norm < 1e-10:
        return [0.0] * CHROMA_BINS
    return (mean / norm).tolist()


def shift_label(semitones: int) -> str:
    """When the candidate resembles the session: as played, or only if transposed.

    - `semitones` is the upward shift from transpose_invariant_score.
    - Shifts above a tritone are stated as the shorter move down.
    - The product never transposes a fragment, so a non-zero shift is a
      condition, not an action.
    """
    up = semitones % CHROMA_BINS
    if up == 0:
        return "as played"
    direction, size = ("up", up) if up <= CHROMA_BINS // 2 else ("down", CHROMA_BINS - up)
    return f"if transposed {direction} {size} semitone{'s' if size > 1 else ''}"
