"""LLM intent layer: parse vague creative intent into ranker-native fields.

Two halves, kept separate:

- parse_intent(): one Gemini call that turns free text ("darker, more
  cinematic, but not too heavy") into ParsedIntent. Called only from
  /api/ranking/intent, never from the rank path, so it adds no ranking
  latency.
- apply_parsed_intent(): a pure function that enriches a RankRequest with a
  ParsedIntent the client echoed back. Live session values always win; the
  LLM only fills blanks and widens the intent token set. Every ranker that
  reads text_intent (rules, text-cosine, audio-cosine) benefits with no
  weight change.
"""

import json
import logging
import os
import threading
from concurrent.futures import Future

from api._clients import get_genai_client as _get_genai_client
from ranking.features import ROLE_TAGS, _intent_tokens, _parse_key, normalize_key
from ranking.schemas import ParsedIntent, RankRequest
from tools.model_mode import model_first

logger = logging.getLogger(__name__)

MAX_TAGS = 8
MIN_BPM, MAX_BPM = 40.0, 220.0
_CACHE_MAX = 256

_cache: dict[str, ParsedIntent] = {}
_cache_lock = threading.Lock()
_inflight: dict[str, Future] = {}


_RESPONSE_SCHEMA = {
    "type": "object",
    "properties": {
        "tags": {"type": "array", "items": {"type": "string"}},
        "roles": {"type": "array", "items": {"type": "string"}},
        "bpm": {"type": "number"},
        "key": {"type": "string"},
    },
    "required": ["tags", "roles"],
}

_PROMPT = """\
You translate a music creator's vague intent into search terms for a loop
recommendation system. The intent may be in any language.

Intent: {text}

Output JSON:
- "tags": 3-8 lowercase English music tags a loop library would use,
  moods, genres, textures, instruments (e.g. "dark", "cinematic",
  "strings", "lofi"). Capture what the creator wants, including softened
  negations ("not too heavy" -> "mellow", not "heavy").
- "roles": track roles the creator seems to want, ONLY from:
  drums, bass, harmony, melody, vocal, fx, chords, percussion. Empty if
  none implied.
- "bpm": a single target tempo, ONLY if the intent clearly implies one
  ("slow ballad" -> 70). Omit when unsure.
- "key": tonic + mode like "a minor", ONLY if explicitly stated. Omit
  when unsure.

Never invent specifics the intent does not support. Vague intent means
tags only.
"""


def _normalize(raw: dict) -> ParsedIntent | None:
    tags = [
        " ".join(str(t).lower().split())
        for t in raw.get("tags", [])
        if str(t).strip()
    ]
    seen: set[str] = set()
    tags = [t for t in tags if not (t in seen or seen.add(t))][:MAX_TAGS]

    roles = sorted(
        {str(r).lower().strip() for r in raw.get("roles", [])} & ROLE_TAGS
    )

    bpm = raw.get("bpm")
    if not isinstance(bpm, (int, float)) or not MIN_BPM <= float(bpm) <= MAX_BPM:
        bpm = None

    key = normalize_key(raw.get("key")) if isinstance(raw.get("key"), str) else None
    if key is not None and _parse_key(key) is None:
        key = None

    if not tags and not roles and bpm is None and key is None:
        return None
    return ParsedIntent(tags=tags, roles=roles, bpm=bpm, key=key)


def parse_intent(text: str) -> ParsedIntent | None:
    """Parse intent text with one structured Gemini call, cached by lower-cased text.

    Returns None on any failure; the caller degrades.
    """
    text = " ".join(text.strip().split())
    if not text:
        return None
    cache_key = text.lower()
    with _cache_lock:
        if cache_key in _cache:
            return _cache[cache_key]
        pending = _inflight.get(cache_key)
        if pending is None:
            own = _inflight[cache_key] = Future()
    if pending is not None:
        try:
            return pending.result(timeout=3.5)
        except TimeoutError:
            return None

    parsed = None
    try:
        parsed = _generate(text)
        return parsed
    finally:
        with _cache_lock:
            if parsed is not None:
                if len(_cache) >= _CACHE_MAX:
                    _cache.pop(next(iter(_cache)))
                _cache[cache_key] = parsed
            _inflight.pop(cache_key, None)
        own.set_result(parsed)


def _generate(text: str) -> ParsedIntent | None:
    from google.genai import types as genai_types

    from tools.generation import check_generation

    model = os.environ.get("INTENT_MODEL", "gemini-3-flash-preview")

    try:
        client = _get_genai_client()
        response = client.models.generate_content(
            model=model,
            contents=_PROMPT.format(text=text),
            config=genai_types.GenerateContentConfig(
                http_options=genai_types.HttpOptions(
                    timeout=3500, retry_options=genai_types.HttpRetryOptions(attempts=1),
                ),
                thinking_config=genai_types.ThinkingConfig(thinking_level="MINIMAL")
                if model == "gemini-3-flash-preview" else None,
                max_output_tokens=512,
                temperature=0.0,
                response_mime_type="application/json",
                response_schema=_RESPONSE_SCHEMA,
            ),
        )
        check_generation(response, "intent")
        raw = json.loads(response.text)
        parsed = _normalize(raw)
    except Exception:
        logger.warning("intent parse failed", exc_info=True)
        return None

    return parsed


def apply_parsed_intent(request: RankRequest) -> RankRequest:
    """Enrich a RankRequest with its session's parsed_intent. Pure, no I/O.

    - text_intent gains the parsed tags and roles as extra tokens, so
      intent_match, novelty and both cosine rankers see the expanded
      vocabulary and not only the words typed.
    - Outside model_first, bpm and key are filled ONLY when the session did not provide
      them: the DAW's value always outranks the LLM's guess.
    """
    session = request.session
    parsed = session.parsed_intent
    if parsed is None:
        return request

    known = _intent_tokens(session.text_intent)
    extra = [t for t in parsed.tags + parsed.roles if t and t not in known]

    updates: dict = {}
    if extra:
        updates["text_intent"] = " ".join(
            part for part in [session.text_intent.strip(), *extra] if part
        )
    # The experiment only expands words. Measured fields stay missing when unknown.
    allow_defaults = not model_first()
    if allow_defaults and session.bpm is None and parsed.bpm is not None:
        updates["bpm"] = parsed.bpm
    if allow_defaults and session.key is None and parsed.key is not None:
        updates["key"] = parsed.key
    if not updates:
        return request
    return request.model_copy(update={"session": session.model_copy(update=updates)})
