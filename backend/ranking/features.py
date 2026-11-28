"""Deterministic ranking features, all normalized to [0, 1].

Every feature must:

- Be computable without network access.
- Return 0.0 when its inputs are missing, and never raise. Missing data is
  never evidence for a recommendation.
"""

import re
from datetime import datetime

ROLE_TAGS = frozenset(
    {"drums", "bass", "harmony", "melody", "vocal", "fx", "chords", "percussion"}
)

# Tempo differences of 25% of the session tempo or more score zero.
_TEMPO_TOLERANCE = 0.25

# Age, relative to the newest candidate, at which recency reaches 0.5. The
# decay is hyperbolic (1 / (1 + age / 30)), so 60 days scores 1/3, not 1/4.
_RECENCY_HALF_LIFE_DAYS = 30.0


def tempo_match(session_bpm: float | None, fragment_bpm: float | None) -> float:
    if session_bpm is None or fragment_bpm is None:
        return 0.0
    ratio = abs(session_bpm - fragment_bpm) / max(session_bpm, 1.0)
    return max(0.0, 1.0 - ratio / _TEMPO_TOLERANCE)


def normalize_key(key: str | None) -> str | None:
    if key is None:
        return None
    normalized = " ".join(key.strip().lower().split())
    # Expand only a trailing abbreviation, so " minor" never becomes
    # " minoror".
    if normalized.endswith(" maj"):
        normalized = normalized[:-4] + " major"
    elif normalized.endswith(" min"):
        normalized = normalized[:-4] + " minor"
    return normalized or None


_COMPACT_KEY = re.compile(r"^([a-g])([#b]?)\s*(m|min|minor|maj|major)?$")


def serving_key(key: str | None) -> str | None:
    """Canonical "<tonic> <mode>" form for a key entering a ranker online.

    - Stored fragments carry compact keys ("Em", "C#m", "Bb", "C"); no suffix
      means major. The intent parser emits "e minor".
    - key_match compares only the two-word form, so both sides go through
      this first.
    - Applied where the product calls a ranker, not inside key_match, so the
      bare tonics the frozen research runs pass ("c", "g#") score as before.
    - Unrecognized strings are returned normalized and otherwise unchanged.
    """
    normalized = normalize_key(key)
    if normalized is None:
        return None
    flat = normalized.replace("♯", "#").replace("♭", "b")
    match = _COMPACT_KEY.match(flat)
    if match is None:
        return normalized
    tonic, accidental, suffix = match.groups()
    mode = "minor" if suffix in ("m", "min", "minor") else "major"
    return f"{tonic}{accidental} {mode}"


def _parse_key(normalized: str) -> tuple[int, str] | None:
    """Return (pitch_class 0-11, mode) from a normalized key string."""
    parts = normalized.split()
    if len(parts) != 2:
        return None
    name_map = {
        "c": 0, "c#": 1, "db": 1, "d": 2, "d#": 3, "eb": 3,
        "e": 4, "f": 5, "f#": 6, "gb": 6, "g": 7, "g#": 8,
        "ab": 8, "a": 9, "a#": 10, "bb": 10, "b": 11,
    }
    pc = name_map.get(parts[0])
    if pc is None:
        return None
    mode = parts[1] if parts[1] in ("major", "minor") else None
    if mode is None:
        return None
    return pc, mode


def key_match(
    session_key: str | None,
    fragment_key: str | None,
    mode: str = "exact",
) -> float:
    """Key compatibility in [0, 1]. Each mode adds to the one before it.

    - exact (default): 1.0 for the same tonic and mode.
    - relative: also 1.0 for relative major/minor (C major and A minor).
    - fifth: also 0.5 for the same mode with tonics a perfect fifth apart
      (Camelot-adjacent).
    """
    left, right = normalize_key(session_key), normalize_key(fragment_key)
    if left is None or right is None:
        return 0.0
    if left == right:
        return 1.0
    if mode == "exact":
        return 0.0

    lp, rp = _parse_key(left), _parse_key(right)
    if lp is None or rp is None:
        return 0.0
    l_pc, l_mode = lp
    r_pc, r_mode = rp

    # A relative minor sits 3 semitones below its major: C major (0) and
    # A minor (9).
    if l_mode != r_mode:
        if l_mode == "major" and (l_pc - 3) % 12 == r_pc:
            return 1.0
        if r_mode == "major" and (r_pc - 3) % 12 == l_pc:
            return 1.0

    if mode == "relative":
        return 0.0

    # Same mode, tonics a perfect fifth apart (5 or 7 semitones).
    interval = abs(l_pc - r_pc) % 12
    if l_mode == r_mode and interval in (5, 7):
        return 0.5

    return 0.0


def session_roles(active_track_types: list[str], context_tags: list[str]) -> set[str]:
    """Roles already present in the session.

    Audiotool reports DAW track kinds (audio, note, ...), never musical roles,
    so roles come from the tags of the fragments already in the session.
    Track types are still read for hosts that report roles directly.
    """
    present = {t.lower() for t in active_track_types} | {t.lower() for t in context_tags}
    return present & ROLE_TAGS


def track_gap(
    active_track_types: list[str], tags: list[str], context_tags: list[str] = ()
) -> float:
    candidate_roles = {t.lower() for t in tags} & ROLE_TAGS
    if not candidate_roles:
        return 0.0
    present = session_roles(active_track_types, context_tags)
    return 1.0 if candidate_roles - present else 0.0


def _intent_tokens(text_intent: str) -> set[str]:
    # Punctuation other than "-" and "_" becomes a space, so it cannot stick
    # to a token: "dark bass, slower bridge" yields {"dark", "bass",
    # "slower", "bridge"} and "bass" can match the tag "bass".
    cleaned = "".join(c if c.isalnum() or c in "-_" else " " for c in text_intent.lower())
    return {t for t in cleaned.split() if t}


def intent_match(text_intent: str, tags: list[str]) -> float:
    intent_tokens = _intent_tokens(text_intent)
    if not intent_tokens:
        return 0.0
    tag_tokens = {t.lower() for t in tags}
    return len(intent_tokens & tag_tokens) / len(intent_tokens)


def novelty(
    tags: list[str],
    active_track_types: list[str],
    text_intent: str,
    context_tags: list[str] = (),
) -> float:
    tag_tokens = {t.lower() for t in tags}
    if not tag_tokens:
        return 0.0
    known = (
        {t.lower() for t in active_track_types}
        | {t.lower() for t in context_tags}
        | _intent_tokens(text_intent)
    )
    return len(tag_tokens - known) / len(tag_tokens)


def tag_overlap(context_tags: list[str], tags: list[str]) -> float:
    left = {t.lower() for t in context_tags}
    right = {t.lower() for t in tags}
    union = left | right
    return len(left & right) / len(union) if union else 0.0


def _parse_iso(value: str) -> datetime | None:
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _as_utc(value):
    """Return the timestamp as aware UTC.

    Timestamps arrive naive (Mongo returns UTC without tzinfo) and aware (ISO
    strings with an offset). Subtracting one kind from the other raises.
    """
    from datetime import UTC

    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def recency(created_at_iso: str, newest_iso: str) -> float:
    created = _parse_iso(created_at_iso)
    newest = _parse_iso(newest_iso)
    if created is None or newest is None:
        return 0.0
    created, newest = _as_utc(created), _as_utc(newest)
    age_days = max(0.0, (newest - created).total_seconds() / 86400.0)
    return 1.0 / (1.0 + age_days / _RECENCY_HALF_LIFE_DAYS)
