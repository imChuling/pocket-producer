"""Supporting evidence for complementary parts, independent of DAW ranking."""
import re

import numpy as np

from ranking import beat_sync

PART_GUIDANCE = (
    "project_fit compares the incoming audio opening with each audio member. "
    "corroborating counts members with two positive acoustic signals. "
    "Optional cross_section_support suggests a shared project across phrases, "
    "never a beat match or permission to align performances. "
    "Use it only as project context. One neighbour cannot justify a whole-project "
    "move. Check words, creator notes and competing projects. If uncertain keep "
    "the take independent. Missing support can reflect free timing or different sections. "
    "arrangement is a short audition cue only. answer means try successive phrases, "
    "layer means try them together at original timing, separate means insufficient "
    "support for those auditions. same_preview may be another take. No mode proves "
    "song identity or authorizes moving a fragment. Motifs can survive transposition "
    "even when the performed pitches clash. Never infer a backing role from similarity. "
    "shared_written_lines counts distinct matching lines in two written drafts. "
    "Check the words for a shared passage and possible variants. Never merge on "
    "a count alone. Preserve expressive timing when a common pulse is uncertain. "
    "In voice_and_backing, coordinated_changes means attacks and changing pitch classes "
    "coincide. repeated_alignment means varied attacks align in both halves at a common "
    "offset with evidence of changing harmony across the opening. It does not measure "
    "a repeated melody or establish song identity. shared_rhythm_seconds measures a "
    "sequence of matched accents with varying gaps. Either may support related_theme "
    "when you can cite a specific motif or creator connection. Do not require lyrics or "
    "identical intervals. Roles alone are insufficient. Missing alignment can reflect "
    "different starts. Keep the stronger same_song_candidate requirements. "
)

_VOICE = re.compile(
    r"\b(?:vocals?|singer|singing|humming|acapella|a cappella)\b|主唱|人声|演唱|哼唱", re.I,
)
_BACKING = re.compile(r"\b(?:accompaniment|backing track|piano|keys|guitar|chords?|arpeggios?|bass|"
                      r"instrumental)\b|伴奏|钢琴|吉他|和弦|贝斯", re.I)
_NEGATIVE = re.compile(
    r"\b(?:no|without|non)[ -]+(?:lead[ -]+)?(?:vocals?|singing)\b|"
    r"\bvocals?[ -]+free\b|无人声|无主唱|纯伴奏", re.I,
)
_NONLEAD = re.compile(
    r"\b(?:backing|background|backup|harmony)[ -]+vocals?\b|"
    r"\bvocal[ -]+(?:chops?|harmony|harmonies)\b|"
    r"伴唱|和声人声", re.I,
)


def wordless_tags(tags):
    """Keep the model's explicit nonverbal vocal class in otherwise generic tags."""
    if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags):
        return tags
    labels = " ".join(tags)
    if any(pattern.search(labels) for pattern in (_VOICE, _NEGATIVE, _BACKING, _NONLEAD)):
        return tags
    return ["wordless vocals", *tags[:3]]


def detected_part(part, voice, tags):
    """Keep the structured classification only when voice and tags permit it."""
    labels = " ".join(t for t in tags if isinstance(t, str))
    if part == "lead_vocal" and voice in ("words", "wordless"):
        if not any(p.search(labels) for p in (_BACKING, _NONLEAD, _NEGATIVE)):
            return "lead_vocal"
    if part == "accompaniment" and voice == "instrumental" and not _VOICE.search(labels):
        return "accompaniment"
    return "unclear"


def _role(doc):
    if doc.get("type") != "audio":
        return None
    # Older recordings and explicit edits use the musician's current tags.
    part = doc.get("detected_part")
    if part and "tags" not in (doc.get("user_edited_fields") or []):
        return {"lead_vocal": "voice", "accompaniment": "backing"}.get(part)
    labels = " ".join(t for t in doc.get("tags") or [] if isinstance(t, str))
    if _NONLEAD.search(labels):
        return None
    voice = bool(_VOICE.search(labels)) and not _NEGATIVE.search(labels)
    backing = bool(_BACKING.search(labels))
    if voice == backing:
        return None  # mixed or unknown
    return "voice" if voice else "backing"


def _frames(doc):
    record = (doc.get("representations") or {}).get("beat_frames")
    return beat_sync.decode_frames(record) if isinstance(record, dict) else None


def _onset(values):
    curve = np.sqrt(values.astype(float))
    curve -= curve.mean()
    return curve / max(1e-8, np.linalg.norm(curve))


def _harmony(clip, n):
    # ~0.5 s bins on the original time axis. Remove sustained pitch-class
    # content so two parts sitting on one static chord cannot pass.
    width = 22
    count = n // width
    power = clip.rms[:count*width].reshape(count, width).mean(axis=1)
    c = clip.chroma[:, :count*width].reshape(12, count, width).mean(axis=2).T
    c = np.maximum(c - np.median(c, axis=1, keepdims=True), 0)
    c /= np.maximum(np.linalg.norm(c, axis=1, keepdims=True), 1e-6)
    return c, power > beat_sync.SILENT_RMS


def _varied_attacks(values):
    from scipy.signal import find_peaks

    peaks = find_peaks(values, height=.20 * np.max(values), distance=6)[0]
    if len(peaks) < 7:
        return False
    short, long = np.percentile(np.diff(peaks), [25, 75])
    return long >= 1.4 * short


def _both_halves(x, y):
    # Test the same offset throughout. A loud isolated downbeat or a long
    # shared rest must not carry both halves of a recording.
    for lag in range(-2, 3):
        a, b = (x[lag:], y[:len(y)-lag]) if lag >= 0 else (y[-lag:], x[:len(x)+lag])
        mid = len(a) // 2
        if a @ b < .22:
            continue
        if all(u @ v >= .04 and np.count_nonzero((u > 0) & (v > 0)) >= 4
               for u, v in [(a[:mid], b[:mid]), (a[mid:], b[mid:])]):
            return True
    return False


def _alignment(left, right):
    """Look for corresponding changes in aligned openings. No tempo or key imputation."""
    if left is None or right is None:
        return None, False
    n = min(len(left.onset), len(right.onset))
    if n < 6 * beat_sync.SAMPLE_RATE / beat_sync.HOP_LENGTH:
        return None, False
    a, active_a = _harmony(left, n)
    b, active_b = _harmony(right, n)
    overlap = active_a & active_b
    if overlap.sum() < 10:
        return None, False
    x, y = _onset(left.onset[:n]), _onset(right.onset[:n])
    # Allow two analysis hops (~46 ms) of performance jitter in either direction.
    sync = np.correlate(x, y, "full")[n-3:n+2].max()
    a, b = a[overlap], b[overlap]
    aligned = (a*b).sum(axis=1).mean()
    baseline = a.mean(axis=0) @ b.mean(axis=0)
    lift = aligned - baseline
    # Strong timing throughout can support parts that share only some
    # chord tones. Still require more overlap than unordered pitch classes.
    repeated = bool(aligned >= .35 and lift >= .035 and _both_halves(x, y)
                    and all(_varied_attacks(c.onset[:n]) for c in (left, right)))
    return bool(sync >= .18 and lift >= .05) or repeated, repeated


def coordinated_changes(left, right):
    return _alignment(left, right)[0]


def complementary_roles(source, other):
    return {_role(source), _role(other)} == {"voice", "backing"}


def shared_rhythm_seconds(left, right):
    """Find a run of matched accents with varying gaps in both openings."""
    from scipy.signal import find_peaks

    fps = beat_sync.SAMPLE_RATE / beat_sync.HOP_LENGTH
    n = min(len(left), len(right))
    peaks = [find_peaks(x[:n], height=.20 * np.max(x[:n]), distance=6)[0]
             for x in (left, right)]
    if min(map(len, peaks)) < 7:
        return None
    # At most one match per peak. Allow fills between common accents.
    a, b = peaks
    i, j = np.nonzero(abs(a[:, None] - b) <= 2)
    if len(i) < 7:
        return None
    breaks = np.flatnonzero((np.diff(i) > 3) | (np.diff(j) > 3)) + 1
    longest = 0.
    for indices in np.split(np.arange(len(i)), breaks):
        if len(indices) < 7:
            continue
        # Cover at least two thirds of the sparser line and half of the
        # denser one. A few chance matches in a busy backing are insufficient.
        spans = [np.ptp(x[indices]) + 1 for x in (i, j)]
        if 3*len(indices) < 2*min(spans) or 2*len(indices) < max(spans):
            continue
        run = (a[i[indices]] + b[j[indices]]) / 2
        gaps = np.diff(run)
        short, long = np.percentile(gaps, [25, 75])
        if long >= 1.4 * short and gaps.max() <= 1.5 * fps:
            longest = max(longest, (run[-1] - run[0]) / fps)
    return round(float(longest), 2) if longest >= 3 else None


def voice_and_backing(source, other):
    if not complementary_roles(source, other):
        return None
    left, right = _frames(source), _frames(other)
    aligned, repeated = _alignment(left, right)
    evidence = {"coordinated_changes": aligned}
    if aligned:
        evidence["repeated_alignment"] = repeated
        evidence["shared_rhythm_seconds"] = shared_rhythm_seconds(left.onset, right.onset)
    return evidence


def comparable_openings(a, b):
    """Include two leads for melodic comparisons, along with complementary pairs."""
    return complementary_roles(a, b) or _role(a) == _role(b) == "voice"


def arrangement_evidence(a, b):
    """Bounded preview for both agents. Only the offline run has full-take evidence."""
    if not comparable_openings(a, b):
        return {}
    left, right = _frames(a), _frames(b)
    if left is None or right is None:
        return {}
    import os

    from ranking.arrangement import compare, load_model

    path = os.getenv("POCKET_ARRANGEMENT_WEIGHTS")
    weights = None
    if path:
        try:
            weights = load_model(path)
        except (OSError, ValueError, TypeError, KeyError):
            pass
    cue = compare(left, right, weights)
    if not cue:
        return {}
    mode = "separate"
    if cue["same_preview"]:
        mode = "same_preview"
    elif _role(a) == _role(b):
        if cue["motif_steps"] >= 6:
            mode = "answer"
    elif cue["support"] is not None and cue["support"] >= 1 and cue["overlap"] >= 0.25:
        mode = "layer"
    return {
        "arrangement": {
            "mode": mode,
            "motif_steps": cue["motif_steps"],
            "tested_layer": cue["support"] is not None,
        }
    }
