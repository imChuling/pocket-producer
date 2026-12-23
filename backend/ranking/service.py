"""Ranking service: resolve adapter, rank, stamp server-side request id."""

import logging
import uuid
from pathlib import Path

from ranking.baselines import RulesRanker
from ranking.registry import FALLBACK_MODEL_ID, RankerRegistry
from ranking.schemas import RankRequest, RankResponse

logger = logging.getLogger(__name__)


class RankingService:
    def __init__(self, registry: RankerRegistry):
        self._registry = registry

    def rank(self, request: RankRequest) -> RankResponse:
        adapter, fallback_used = self._registry.resolve(request.model_id)
        try:
            response = adapter.rank(request)
        except Exception:
            # Any adapter failure falls back to the deterministic rules
            # ranker. fallback_used and this log line record it.
            logger.warning(
                "ranker %s failed; falling back to rules", adapter.model_id,
                exc_info=True,
            )
            adapter, _ = self._registry.resolve(FALLBACK_MODEL_ID)
            response = adapter.rank(request)
            fallback_used = True
        return response.model_copy(
            update={
                "request_id": str(uuid.uuid4()),
                "model_id": adapter.model_id,
                "fallback_used": fallback_used,
            }
        )

    def rank_fallback(self, request: RankRequest) -> RankResponse:
        adapter, _ = self._registry.resolve(FALLBACK_MODEL_ID)
        response = adapter.rank(request)
        return response.model_copy(
            update={
                "request_id": str(uuid.uuid4()),
                "model_id": adapter.model_id,
                "fallback_used": True,
            }
        )

    def ready_role(self, vector):
        probe, fallback = self._registry.resolve("role-gap-v1")
        return None if fallback else probe.ready_role(vector)

    def model_cards(self) -> list[dict]:
        return [
            getattr(adapter, "model_card", None) or {"id": adapter.model_id}
            for adapter in self._registry.adapters()
        ]


def default_service() -> RankingService:
    import os

    from ranking.mean_session import MeanSessionRanker
    from ranking.recency import RecencyRanker
    from ranking.text_cosine import TextCosineRanker
    from tools.model_mode import model_first

    registry = RankerRegistry()
    registry.register(RulesRanker())
    registry.register(RecencyRanker())
    # Falls back automatically until session region audio is available.
    registry.register(MeanSessionRanker())

    def encode_intent_text(text: str) -> list[float]:
        # Same frozen Voyage model that produced the stored text vectors. An
        # API failure falls back to rules through the service.
        from tools.embedding import embed_query

        return embed_query(text)

    if not model_first():
        registry.register(TextCosineRanker(text_encoder=encode_intent_text))

    if os.environ.get("POCKET_ENABLE_CLAP") == "1":
        from functools import lru_cache

        from ranking.adapters import shared as clap
        from ranking.audio_cosine import AudioCosineRanker
        from ranking.role_gap_ranker import RoleGapRanker

        # The same intent text is re-ranked on every "Suggest" click. Caching
        # keeps those requests off the shared inference lock, which a
        # concurrent session-embed call may hold for several seconds.
        @lru_cache(maxsize=256)
        def encode_intent_audio_space(text: str) -> list[float]:
            return clap.encode_text([text])[0].tolist()

        registry.register(AudioCosineRanker(text_encoder=encode_intent_audio_space))
        registry.register(RoleGapRanker(adapter=clap))

    from ranking.harmonic_ranker import HarmonicFitRanker

    registry.register(HarmonicFitRanker())

    from ranking.beat_fit_ranker import BeatFitRanker

    registry.register(BeatFitRanker())

    from ranking.grouping import resolve_artifact

    fusion_weights = resolve_artifact(
        os.environ.get("POCKET_FUSION_WEIGHTS", "artifacts/fusion-deploy/weights.json")
    )

    if fusion_weights.is_file():
        from ranking.fusion_ranker import FusionRanker, load_weights

        try:
            artifact = load_weights(fusion_weights)
            registry.register(FusionRanker(artifact))
            if model_first():
                from ranking.cross_role import CrossRoleRanker

                registry.register(CrossRoleRanker(artifact["weights"]))
            logger.info("registered fusion-5sig-v1 from %s", fusion_weights)
        except Exception:
            logger.warning(
                "failed to load fusion weights from %s", fusion_weights, exc_info=True
            )
    else:
        logger.warning(
            "fusion weights not found at %s; fusion-5sig-v1 is not registered",
            fusion_weights,
        )

    ladder_dir = os.environ.get("POCKET_LADDER_DIR", "")
    if ladder_dir:
        from ranking.ladder_adapter import LadderRankerAdapter

        base = Path(ladder_dir)
        for model_id in ("linear-v1", "deepsets-v1", "pocketrank-context-v1"):
            checkpoint = base / model_id
            if (checkpoint / "model.safetensors").is_file():
                try:
                    registry.register(LadderRankerAdapter(model_id, checkpoint))
                    logger.info("registered ladder model %s from %s", model_id, checkpoint)
                except Exception:
                    logger.warning("failed to load %s from %s", model_id, checkpoint, exc_info=True)

    return RankingService(registry)
