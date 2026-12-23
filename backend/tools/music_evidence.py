"""Conservative evidence for library tagging. Never used to score a DAW session."""

import re
from itertools import groupby

import numpy as np

_NAMES = "C C# D D# E F F# G G# A A# B".split()
_PREVIEW_SECONDS = 24


def _track(y, sr):
    """Quantize stable, isolated spectral peaks. Abstain on overlapping tones."""
    width = round(0.096 * sr)
    hop = round(0.04 * sr)
    if len(y) < width:
        return []
    window = np.hanning(width)
    fft_size = 1 << (2 * width - 1).bit_length()
    low, high = max(2, round(70 * fft_size / sr)), min(fft_size // 2, round(1400 * fft_size / sr))
    frames = np.lib.stride_tricks.sliding_window_view(y, width)[::hop]
    track = []
    # Bound temporary FFT allocations even on a high-rate recording.
    for start in range(0, len(frames), 16):
        batch = frames[start : start + 16] * window
        spectra = abs(np.fft.rfft(batch, n=fft_size))
        for row in spectra:
            k = int(np.argmax(row[low:high])) + low
            # The Hann main lobe must carry most of the energy.
            radius = round(2 * fft_size / width)
            power = row * row
            fraction = power[max(0, k - radius) : k + radius + 1].sum() / max(power.sum(), 1e-12)
            if fraction < 0.68 or row[k] < 0.0002 * width:
                track.append(None)
                continue
            left, mid, right = row[k - 1 : k + 2]
            offset = 0.5 * (right - left) / max(2 * mid - left - right, 1e-12)
            freq = (k + np.clip(offset, -0.5, 0.5)) * sr / fft_size
            pitch = 69 + 12 * np.log2(freq / 440)
            track.append(int(round(pitch)) if abs(round(pitch) - pitch) < 0.36 else None)
    return track


def listen(y, sr):
    """A short mono preview, independent of Torch, Numba and librosa imports."""
    track = _track(y[: sr * _PREVIEW_SECONDS], sr)
    runs = []
    end = 0
    for pitch, group in groupby(track):
        length = sum(1 for _ in group)
        if pitch is not None and length >= 3:
            if runs and runs[-1][0] == pitch and end - runs[-1][2] <= 2:
                runs[-1] = (pitch, runs[-1][1], end + length)
            else:
                runs.append((pitch, end, end + length))
        end += length

    # Do not infer an interval across a rest or an ambiguous passage.
    coverage = sum(stop - start for _, start, stop in runs) / max(1, len(track))
    if coverage < 0.5:
        runs = []
    classes = sorted({pitch % 12 for pitch, _, _ in runs})
    phrases = []
    last = -10
    for pitch, start, stop in runs:
        if start - last > 5:
            phrases.append([])
        phrases[-1].append(pitch)
        last = stop
    sequence = max(phrases, key=len, default=[])
    steps = [b - a for a, b in zip(sequence, sequence[1:])]
    # A repeated pitch sequence is evidence for a motif, not a section
    # label. Check within a phrase and across distinct phrase boundaries.
    repeated = any(
        phrase[i : i + n] == phrase[i + n : i + 2 * n] and len(set(phrase[i : i + n])) > 1
        for phrase in phrases
        for n in range(3, min(12, len(phrase) // 2) + 1)
        for i in range(len(phrase) - 2 * n + 1)
    ) or any(
        len(phrase) >= 3 and len(set(phrase)) > 1 and phrase in phrases[:i]
        for i, phrase in enumerate(phrases)
    )
    all_steps = [b - a for phrase in phrases for a, b in zip(phrase, phrase[1:]) if a != b]
    contour = None
    if all_steps:
        contour = "rising" if min(all_steps) > 0 else "falling" if max(all_steps) < 0 else "mixed"
    return {
        "duration_sec": round(len(y) / sr, 2),
        "preview_sec": min(len(y) / sr, _PREVIEW_SECONDS),
        "pitch_classes": [_NAMES[i] for i in classes],
        "intervals": steps[:24],
        "phrase_count": len(phrases),
        "contour": contour,
        "repetition": repeated,
        "key_supported": len(classes) >= 4 if runs else None,
    }


def tonal_estimate(chroma):
    """Score all 24 tonics/modes. Require a triad and an unambiguous lead."""
    power = np.asarray(chroma, dtype=float)
    if not np.isfinite(power).all() or power.max() <= 0:
        return None, None
    closure = None
    if power.ndim == 2:
        # When the opening and ending agree on a clear pitch, that weak
        # tonic cue can disambiguate relative modes with the same scale.
        width = max(1, min(12, power.shape[1] // 8))
        ends = [power[:, :width].mean(axis=1), power[:, -width:].mean(axis=1)]
        root = int(ends[0].argmax())
        if all(e[root] > 0.3 and e[root] > 2 * np.delete(e, root).max() for e in ends):
            closure = root
        power = power.mean(axis=1)
    power = power / power.max()
    if np.count_nonzero(power >= 0.22) < 4:
        return None, None
    scores = []
    for tonic in range(12):
        c = np.roll(power, -tonic)
        for mode, third, sixth, seventh in (("major", 4, 9, 11), ("minor", 3, 8, 10)):
            if min(c[0], c[third], c[7]) < 0.22 or c[third] <= c[7 - third] + 0.10:
                continue
            scale = c[[0, 2, third, 5, 7, sixth, seventh]].sum() / c.sum()
            if scale >= 0.72:
                score = scale + 0.4 * c[0] + 0.2 * c[third] + 0.2 * c[7]
                scores.append((score + (0.15 if closure == tonic else 0), tonic, mode))
    scores.sort(reverse=True)
    if not scores or (len(scores) > 1 and scores[0][0] - scores[1][0] < 0.12):
        return None, None
    _, tonic, mode = scores[0]
    return _NAMES[tonic], mode


# Keep exact interval names out of unconstrained generated prose. Numeric
# intervals and key come only from the analysis fields. Never filter lyrics.
_SPECIFIC = re.compile(
    r"\b(?:minor|major|perfect|augmented|diminished|tritone|octave|semitones?|"
    r"whole[- ]tones?|half[- ]steps?|[a-g][#b]?m|[a-g][#b]? (?:key|mode)|"
    r"(?:key of|in the key of) [a-g][#b]?|(?:flat|sharp) (?:second|third|fifth))\b"
    r"|[大小增减純纯][二三四五六七八]度|大小调|[大小]调|半音|八度",
    re.I,
)
_DIRECTION = re.compile(r"\b(?:descending|ascending|falling|rising)\b|上行|下行", re.I)
_SECTION = re.compile(r"\b(?:chorus|verse|bridge|prechorus|outro)\b|主歌|副歌|桥段", re.I)


def constrain(result, facts):
    """Apply evidence before embedding, project lookup or persistence."""
    out = dict(result)
    out["key"] = None
    out["bpm"] = None
    short = facts.get("duration_sec", 0) < 15
    has_words = bool(out.get("transcript"))
    motif = bool(facts.get("intervals")) and not has_words
    hint = out.get("structure_hint")
    if hint not in {
        "melodic_motif",
        "lyric_fragment",
        "verse_candidate",
        "chorus_candidate",
        "hook_candidate",
        "bridge_candidate",
        "near_complete_demo",
    }:
        hint = None
    if hint == "lyric_fragment" and not has_words:
        hint = None
    elif hint == "hook_candidate" and not facts.get("repetition"):
        hint = "melodic_motif" if motif else None
    elif hint in {"verse_candidate", "chorus_candidate", "bridge_candidate", "near_complete_demo"}:
        sections = facts.get("phrase_count", 0)
        # A lone excerpt does not locate a bridge or establish a whole demo.
        if (
            short
            or not has_words
            or hint in {"near_complete_demo", "bridge_candidate"}
            or (hint == "chorus_candidate" and not facts.get("repetition"))
            or (hint == "verse_candidate" and sections < 2)
        ):
            hint = "melodic_motif" if motif else None
    elif hint == "melodic_motif" and not motif:
        hint = None
    out["structure_hint"] = hint

    def safe(value):
        if not isinstance(value, str) or _SPECIFIC.search(value):
            return False
        if _SECTION.search(value):
            return False
        direction = _DIRECTION.search(value)
        if not direction:
            return True
        # A local pitch trace cannot establish a global direction in a long take.
        expected = (
            "rising" if direction[0].lower() in {"ascending", "rising", "上行"} else "falling"
        )
        return facts.get("contour") == expected and facts.get("duration_sec", 0) <= _PREVIEW_SECONDS

    for field in ("tags", "style", "themes", "emotions"):
        out[field] = [v for v in (out.get(field) or []) if safe(v)]
    if not out["tags"]:
        out["tags"] = ["melodic motif" if motif else "audio sketch"]
    if not safe(out.get("title")):
        out["title"] = out["tags"][0].capitalize()
    if not safe(out.get("suggestion")):
        out["suggestion"] = "Try recording a variation and compare the two phrases."
    return out
