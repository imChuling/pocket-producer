"""Gemini request bounds and content-free usage counters for the music pipeline."""
import logging
from contextlib import contextmanager
from contextvars import ContextVar

logger = logging.getLogger(__name__)


class GenerationLimitError(ValueError):
    """Stop without another inference or an automatic project decision."""


# An AgentTool can create a new Runner. Its tasks inherit the same iterator
# while two concurrent grouping requests have independent budgets.
_turns = ContextVar("grouping_turns", default=None)


@contextmanager
def grouping_budget(limit):
    token = _turns.set(iter(range(limit)))
    try:
        yield
    finally:
        _turns.reset(token)


def count_turn(callback_context, llm_request):
    turns = _turns.get()
    if turns is not None and next(turns, None) is None:
        raise GenerationLimitError("Grouping turn budget exhausted")


def validate_turn(callback_context, llm_response):
    check_generation(llm_response, callback_context.agent_name)


def bounded_config(tokens, seconds, **kwargs):
    from google.genai import types

    return types.GenerateContentConfig(
        max_output_tokens=tokens,
        http_options=types.HttpOptions(
            timeout=max(1, int(seconds * 1000)),
            retry_options=types.HttpRetryOptions(attempts=1),
        ),
        **kwargs,
    )


def check_generation(result, stage):
    """Accept ordinary completions only. Never log prompts, tags or responses."""
    usage = getattr(result, "usage_metadata", None)
    candidates = getattr(result, "candidates", None)
    first = candidates[0] if isinstance(candidates, list) and candidates else result
    reason = getattr(first, "finish_reason", None)
    status = getattr(reason, "value", reason)
    logger.info(
        "Gemini stage=%s finish=%s input=%s output=%s thinking=%s",
        stage, status, getattr(usage, "prompt_token_count", None),
        getattr(usage, "candidates_token_count", None),
        getattr(usage, "thoughts_token_count", None),
    )
    if isinstance(status, str) and status != "STOP":
        raise GenerationLimitError("Incomplete model generation")
