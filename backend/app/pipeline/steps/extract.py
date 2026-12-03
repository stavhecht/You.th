"""Stage 1 — extract claims and ingredients (LLM call 1)."""

from __future__ import annotations

import logging

from app.domain.contracts import ExtractionInput
from app.llm.base import ExtractionClient, LLMError
from app.pipeline.question_terms import missing_terms
from app.pipeline.stages import PipelineContext, StageError, StageName

logger = logging.getLogger(__name__)


class ExtractStage:
    name = StageName.EXTRACT

    def __init__(self, client: ExtractionClient) -> None:
        self._client = client

    async def run(self, ctx: PipelineContext) -> PipelineContext:
        """Turn topic + optional blurb into structured claims and ingredients."""
        try:
            result = await self._client.extract(
                ExtractionInput(topic=ctx.topic, blurb=ctx.blurb)
            )
        except LLMError as exc:
            # Before raising: a failure after the provider answered is billed
            # like a success, and the context is mutated in place so the
            # orchestrator still sees it on a run that never returns one.
            ctx.record_usage(self.name, exc.model, exc.usage)
            raise StageError(self.name, str(exc), retryable=exc.retryable) from exc

        ctx.record_usage(self.name, result.model, result.usage)

        # A first answer that dropped who the question is about, what it compares with,
        # or a number it names is asked again, once, naming what it dropped. The answer
        # that keeps more of the question wins; a failed second ask keeps the first, since
        # the first is a usable answer and this is a second chance, not a gate.
        dropped = missing_terms(ctx.topic, result.output)
        still_missing = dropped
        if dropped:
            try:
                retry = await self._client.extract(
                    ExtractionInput(topic=ctx.topic, blurb=ctx.blurb, missing_terms=dropped)
                )
            except LLMError as exc:
                ctx.record_usage(self.name, exc.model, exc.usage)
                logger.warning("extraction re-ask failed, keeping the first answer: %s", exc)
            else:
                ctx.record_usage(self.name, retry.model, retry.usage)
                retry_missing = missing_terms(ctx.topic, retry.output)
                if len(retry_missing) < len(dropped):
                    result, still_missing = retry, retry_missing

        # Claim count is the fan-out multiplier for everything downstream (two
        # queries per provider per claim), so it is the first number to look at
        # when a run is unexpectedly slow or expensive.
        ctx.record_metrics(
            self.name,
            {
                "claims": len(result.output.target_claims),
                "ingredients": len(result.output.ingredients),
                "question_terms_dropped": dropped,
                "question_terms_missing": still_missing,
            },
        )

        return ctx.model_copy(update={"extraction": result.output})
