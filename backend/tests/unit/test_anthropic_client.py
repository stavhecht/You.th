"""The hosted Claude path, against stubbed HTTP responses — no priced call.

Nothing in this codebase has ever called Anthropic, so these tests stand in for
the first real response. They run the real SDK (``AsyncAnthropic``) over an
``httpx.MockTransport``: request building, headers and serialisation are the
SDK's own, and only the network answer is ours. The responses follow the
documented Messages API shape (``platform.claude.com/docs/en/api/messages``,
checked 2026-12-03): ``content`` blocks with ``thinking`` before ``text``,
``stop_reason``, and ``usage`` with ``input_tokens`` as the *uncached*
remainder beside the two cache counters.

What they found (fixed in the same change): ``messages.parse()`` validated
inside the SDK, so a truncated, refused or contract-breaking response escaped
as a bare ``pydantic.ValidationError``, with its billed tokens lost and the
truncation message never reached; and the workspace header an
organization-scoped key requires was never sent.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from decimal import Decimal
from typing import Any

import httpx
import pytest
from anthropic import AsyncAnthropic

from app.config import Settings
from app.domain.contracts import (
    ArticleBody,
    ExtractionInput,
    ExtractionOutput,
    ReaderEditInput,
    SupportInput,
    SynthesisInput,
    SynthesisOutput,
)
from app.domain.enums import Verdict
from app.llm import anthropic_client
from app.llm.anthropic_client import (
    ADAPTIVE_THINKING,
    APPRAISAL_MAX_TOKENS,
    EXTRACTION_MAX_TOKENS,
    SYNTHESIS_MAX_TOKENS,
    AnthropicAppraisalClient,
    AnthropicExtractionClient,
    AnthropicSynthesisClient,
    build_anthropic_client,
)
from app.llm.base import LLMError, RefusalError, TokenUsage
from app.llm.factory import build_appraisal_client, build_generative_clients
from app.llm.pricing import PRICES, cost_usd
from app.llm.prompts.extraction import EXTRACTION_SYSTEM_PROMPT
from app.pipeline.stages import PipelineContext, StageError
from app.pipeline.steps.extract import ExtractStage

MODEL = "claude-sonnet-5"
QUALIFIED = "anthropic/claude-sonnet-5"
EXTRACTION_IN = ExtractionInput(topic="ashwagandha for stress")
GOOD_EXTRACTION = {
    "product": "ashwagandha",
    "target_claims": ["reduces stress"],
    "ingredients": ["ashwagandha root extract"],
}

Handler = Callable[[httpx.Request], httpx.Response]


class Recorder:
    """Answers each request with the next canned response and keeps the requests."""

    def __init__(self, *responses: httpx.Response) -> None:
        self._responses = list(responses)
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self._responses.pop(0)

    def body(self, index: int = 0) -> dict[str, Any]:
        parsed: dict[str, Any] = json.loads(self.requests[index].content)
        return parsed


def _client(handler: Handler, *, workspace_id: str = "") -> AsyncAnthropic:
    """The production builder, with the network swapped and retries off."""
    real = build_anthropic_client("sk-ant-test", workspace_id)
    return real.with_options(
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        max_retries=0,
    )


def _message(
    text: str,
    *,
    stop_reason: str = "end_turn",
    usage: dict[str, int] | None = None,
    thinking: bool = True,
    stop_details: dict[str, Any] | None = None,
) -> httpx.Response:
    content: list[dict[str, Any]] = []
    if thinking:
        content.append({"type": "thinking", "thinking": "", "signature": "sig-abc"})
    if text:
        content.append({"type": "text", "text": text})
    body: dict[str, Any] = {
        "id": "msg_test",
        "type": "message",
        "role": "assistant",
        "model": MODEL,
        "content": content,
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": usage
        or {
            "input_tokens": 300,
            "output_tokens": 120,
            "cache_read_input_tokens": 0,
            "cache_creation_input_tokens": 0,
        },
    }
    if stop_details is not None:
        body["stop_details"] = stop_details
    return httpx.Response(200, json=body)


def _error(status: int, kind: str) -> httpx.Response:
    return httpx.Response(
        status,
        json={"type": "error", "error": {"type": kind, "message": f"{kind} from stub"}},
    )


def _synthesis_json() -> str:
    return SynthesisOutput(
        headline="Ashwagandha and stress",
        verdict=Verdict.MIXED,
        summary="Trials found a small effect on reported stress.",
        body=ArticleBody(
            beat_1_claim="Ashwagandha is said to reduce stress.",
            beat_2_evidence="One trial found lower stress scores [S1].",
            beat_3_bottom_line="The effect is small.",
        ),
    ).model_dump_json()


# ---------------------------------------------------------------------------
# Request building.
# ---------------------------------------------------------------------------


async def test_extraction_sends_the_documented_request_shape() -> None:
    rec = Recorder(_message(json.dumps(GOOD_EXTRACTION)))
    await AnthropicExtractionClient(_client(rec), MODEL).extract(EXTRACTION_IN)

    request = rec.requests[0]
    assert request.method == "POST"
    assert request.url.path == "/v1/messages"
    assert request.headers["x-api-key"] == "sk-ant-test"
    assert request.headers["anthropic-version"]

    body = rec.body()
    assert body["model"] == MODEL
    assert body["max_tokens"] == EXTRACTION_MAX_TOKENS
    assert body["thinking"] == ADAPTIVE_THINKING
    assert body["system"] == [
        {
            "type": "text",
            "text": EXTRACTION_SYSTEM_PROMPT,
            "cache_control": {"type": "ephemeral"},
        }
    ]
    assert body["messages"] == [
        {"role": "user", "content": body["messages"][0]["content"]}
    ]
    assert "ashwagandha for stress" in body["messages"][0]["content"]
    fmt = body["output_config"]["format"]
    assert fmt["type"] == "json_schema"
    assert set(fmt["schema"]["properties"]) == {"product", "target_claims", "ingredients"}
    assert fmt["schema"]["additionalProperties"] is False


async def test_no_sampling_parameter_or_prefill_is_ever_sent() -> None:
    """Opus 5 and later reject temperature/top_p/top_k and assistant prefill."""
    rec = Recorder(_message(json.dumps(GOOD_EXTRACTION)))
    await AnthropicExtractionClient(_client(rec), MODEL).extract(EXTRACTION_IN)
    body = rec.body()
    for banned in ("temperature", "top_p", "top_k", "stream", "output_format"):
        assert banned not in body
    assert body["messages"][-1]["role"] == "user"


async def test_the_system_prompt_is_byte_stable_across_calls() -> None:
    """Anything per-call in the prefix would invalidate the cache."""
    rec = Recorder(
        _message(json.dumps(GOOD_EXTRACTION)), _message(json.dumps(GOOD_EXTRACTION))
    )
    client = AnthropicExtractionClient(_client(rec), MODEL)
    await client.extract(EXTRACTION_IN)
    await client.extract(ExtractionInput(topic="creatine for memory"))
    assert rec.body(0)["system"] == rec.body(1)["system"]
    assert rec.body(0)["messages"] != rec.body(1)["messages"]


async def test_the_workspace_header_is_sent_when_configured() -> None:
    """An organization-scoped key 400s on every call without it."""
    rec = Recorder(_message(json.dumps(GOOD_EXTRACTION)))
    await AnthropicExtractionClient(
        _client(rec, workspace_id="wrkspc_01Test"), MODEL
    ).extract(EXTRACTION_IN)
    assert rec.requests[0].headers["anthropic-workspace-id"] == "wrkspc_01Test"


async def test_no_workspace_header_when_unset() -> None:
    rec = Recorder(_message(json.dumps(GOOD_EXTRACTION)))
    await AnthropicExtractionClient(_client(rec), MODEL).extract(EXTRACTION_IN)
    assert "anthropic-workspace-id" not in rec.requests[0].headers


async def test_each_call_gets_its_own_budget_and_schema() -> None:
    synthesis_input = SynthesisInput(
        product="ashwagandha", target_claims=["reduces stress"], sources=[]
    )
    rec = Recorder(
        _message(_synthesis_json()),
        _message(json.dumps({"sentences": ["Easier words."]})),
        _message(
            json.dumps(
                {"items": [{"sentence": 1, "quote": "none", "verdict": "not_supported"}]}
            )
        ),
    )
    client = _client(rec)
    await AnthropicSynthesisClient(client, MODEL).synthesize(synthesis_input)
    await AnthropicSynthesisClient(client, MODEL).edit_for_readers(
        ReaderEditInput(product="x", earlier=[], paragraph="Hard words.", max_sentences=2)
    )
    await AnthropicAppraisalClient(client, MODEL).support(
        SupportInput(handle="S1", title="t", abstract="a", sentences=["s"])
    )
    assert rec.body(0)["max_tokens"] == SYNTHESIS_MAX_TOKENS
    assert "headline" in rec.body(0)["output_config"]["format"]["schema"]["properties"]
    assert set(rec.body(1)["output_config"]["format"]["schema"]["properties"]) == {
        "sentences"
    }
    assert rec.body(2)["max_tokens"] == APPRAISAL_MAX_TOKENS
    assert all(rec.body(i)["thinking"] == ADAPTIVE_THINKING for i in range(3))


# ---------------------------------------------------------------------------
# Response parsing and usage.
# ---------------------------------------------------------------------------


async def test_a_good_response_parses_and_reports_its_model_and_tokens() -> None:
    rec = Recorder(
        _message(
            json.dumps(GOOD_EXTRACTION),
            usage={
                "input_tokens": 306,
                "output_tokens": 48,
                "cache_read_input_tokens": 1_000,
                "cache_creation_input_tokens": 200,
            },
        )
    )
    result = await AnthropicExtractionClient(_client(rec), MODEL).extract(EXTRACTION_IN)

    assert result.output == ExtractionOutput(**GOOD_EXTRACTION)
    assert result.model == QUALIFIED
    assert result.usage == TokenUsage(
        input_tokens=306, output_tokens=48, cache_read_tokens=1_000, cache_write_tokens=200
    )


async def test_thinking_blocks_are_not_mistaken_for_the_answer() -> None:
    rec = Recorder(_message(json.dumps(GOOD_EXTRACTION), thinking=True))
    result = await AnthropicExtractionClient(_client(rec), MODEL).extract(EXTRACTION_IN)
    assert result.output.product == "ashwagandha"


async def test_usage_with_null_cache_fields_reads_as_zero() -> None:
    """The API may send the cache counters as null when no cache was touched."""
    rec = Recorder(
        _message(
            json.dumps(GOOD_EXTRACTION),
            usage={"input_tokens": 10, "output_tokens": 5},
        )
    )
    result = await AnthropicExtractionClient(_client(rec), MODEL).extract(EXTRACTION_IN)
    assert result.usage == TokenUsage(input_tokens=10, output_tokens=5)


# ---------------------------------------------------------------------------
# Failures after the model answered: classified, and billed.
# ---------------------------------------------------------------------------


async def test_truncation_names_max_tokens_and_keeps_its_tokens() -> None:
    """Before 2026-12-03 this escaped as a pydantic.ValidationError from the SDK."""
    rec = Recorder(
        _message(
            '{"product": "ashwag',
            stop_reason="max_tokens",
            usage={"input_tokens": 300, "output_tokens": EXTRACTION_MAX_TOKENS},
        )
    )
    with pytest.raises(LLMError) as caught:
        await AnthropicExtractionClient(_client(rec), MODEL).extract(EXTRACTION_IN)

    assert not isinstance(caught.value, RefusalError)
    assert "max_tokens" in str(caught.value)
    assert caught.value.usage.output_tokens == EXTRACTION_MAX_TOKENS
    assert caught.value.model == QUALIFIED
    assert caught.value.retryable is False
    assert len(rec.requests) == 1, "the identical request would truncate again"


async def test_truncation_with_no_text_at_all_is_still_truncation() -> None:
    """Thinking can spend the whole budget before any visible output."""
    rec = Recorder(
        _message("", stop_reason="max_tokens", usage={"input_tokens": 1, "output_tokens": 9})
    )
    with pytest.raises(LLMError, match="max_tokens"):
        await AnthropicExtractionClient(_client(rec), MODEL).extract(EXTRACTION_IN)


async def test_a_refusal_raises_refusal_error_with_its_category_and_tokens() -> None:
    rec = Recorder(
        _message(
            "I can't help with that.",
            stop_reason="refusal",
            stop_details={"type": "refusal", "category": "bio", "explanation": None},
            usage={"input_tokens": 300, "output_tokens": 12},
        )
    )
    with pytest.raises(RefusalError) as caught:
        await AnthropicExtractionClient(_client(rec), MODEL).extract(EXTRACTION_IN)

    assert "category=bio" in str(caught.value)
    assert caught.value.usage == TokenUsage(input_tokens=300, output_tokens=12)
    assert caught.value.retryable is False
    assert len(rec.requests) == 1


async def test_a_contract_breach_is_repaired_once_with_the_whole_turn_replayed() -> None:
    """The schema constrains shape; Python validators (here, at most 6 claims) do not
    reach the API's grammar, so they are checked here and fed back once."""
    seven = {**GOOD_EXTRACTION, "target_claims": [f"claim {i}" for i in range(7)]}
    rec = Recorder(
        _message(json.dumps(seven), usage={"input_tokens": 300, "output_tokens": 100}),
        _message(json.dumps(GOOD_EXTRACTION), usage={"input_tokens": 500, "output_tokens": 60}),
    )
    result = await AnthropicExtractionClient(_client(rec), MODEL).extract(EXTRACTION_IN)

    assert result.output.target_claims == ["reduces stress"]
    assert result.usage == TokenUsage(input_tokens=800, output_tokens=160)

    second = rec.body(1)["messages"]
    assert [m["role"] for m in second] == ["user", "assistant", "user"]
    assert second[0] == rec.body(0)["messages"][0]
    replayed = second[1]["content"]
    assert [block["type"] for block in replayed] == ["thinking", "text"]
    assert replayed[0]["signature"] == "sig-abc"
    assert "target_claims" in second[2]["content"]


async def test_a_second_breach_fails_with_both_attempts_billed_and_the_text_kept() -> None:
    bad = json.dumps({**GOOD_EXTRACTION, "product": ""})
    rec = Recorder(
        _message(bad, usage={"input_tokens": 300, "output_tokens": 100}),
        _message(bad, usage={"input_tokens": 500, "output_tokens": 90}),
    )
    with pytest.raises(LLMError) as caught:
        await AnthropicExtractionClient(_client(rec), MODEL).extract(EXTRACTION_IN)

    assert "after 2 attempts" in str(caught.value)
    assert caught.value.usage == TokenUsage(input_tokens=800, output_tokens=190)
    assert caught.value.model == QUALIFIED
    assert caught.value.content == bad
    assert caught.value.retryable is False


async def test_a_transport_failure_during_repair_keeps_the_first_attempts_tokens() -> None:
    bad = json.dumps({**GOOD_EXTRACTION, "product": ""})
    rec = Recorder(
        _message(bad, usage={"input_tokens": 300, "output_tokens": 100}),
        _error(529, "overloaded_error"),
    )
    with pytest.raises(LLMError) as caught:
        await AnthropicExtractionClient(_client(rec), MODEL).extract(EXTRACTION_IN)

    assert caught.value.retryable is True
    assert caught.value.usage == TokenUsage(input_tokens=300, output_tokens=100)
    assert caught.value.model == QUALIFIED


# ---------------------------------------------------------------------------
# Transport errors: nothing billed, and classified for the worker's retry.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("status", "kind", "retryable"),
    [
        (400, "invalid_request_error", False),
        (401, "authentication_error", False),
        (403, "permission_error", False),
        (404, "not_found_error", False),
        (429, "rate_limit_error", True),
        (500, "api_error", True),
        (529, "overloaded_error", True),
    ],
)
async def test_http_errors_become_llm_errors_classified_for_retry(
    status: int, kind: str, retryable: bool
) -> None:
    rec = Recorder(_error(status, kind))
    with pytest.raises(LLMError) as caught:
        await AnthropicExtractionClient(_client(rec), MODEL).extract(EXTRACTION_IN)

    assert caught.value.retryable is retryable
    assert caught.value.usage == TokenUsage(), "a rejected request consumed nothing"
    assert caught.value.model == ""
    assert "extraction call failed" in str(caught.value)


async def test_a_connection_failure_is_retryable() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    with pytest.raises(LLMError) as caught:
        await AnthropicExtractionClient(_client(refuse), MODEL).extract(EXTRACTION_IN)
    assert caught.value.retryable is True


async def test_the_missing_workspace_error_is_permanent_and_says_so() -> None:
    """The exact failure CLAUDE.md predicts for this key without the header."""
    rec = Recorder(
        httpx.Response(
            400,
            json={
                "type": "error",
                "error": {
                    "type": "invalid_request_error",
                    "message": "anthropic-workspace-id is required when authenticating "
                    "with an identity-linked API key",
                },
            },
        )
    )
    with pytest.raises(LLMError, match="anthropic-workspace-id") as caught:
        await AnthropicExtractionClient(_client(rec), MODEL).extract(EXTRACTION_IN)
    assert caught.value.retryable is False


# ---------------------------------------------------------------------------
# Through the stage: the ledger sees what the client reports.
# ---------------------------------------------------------------------------


async def test_the_extract_stage_records_a_truncated_calls_tokens() -> None:
    rec = Recorder(
        _message(
            "", stop_reason="max_tokens", usage={"input_tokens": 300, "output_tokens": 4_000}
        )
    )
    ctx = PipelineContext(run_id="r1", topic="ashwagandha for stress")
    with pytest.raises(StageError):
        await ExtractStage(AnthropicExtractionClient(_client(rec), MODEL)).run(ctx)

    recorded = ctx.usage_by_stage["extract"]
    assert recorded.model == QUALIFIED
    assert recorded.usage.output_tokens == 4_000
    assert cost_usd(recorded.model, recorded.usage) == Decimal("0.040600")


async def test_the_extract_stage_prices_a_successful_call() -> None:
    rec = Recorder(
        _message(
            json.dumps(GOOD_EXTRACTION),
            usage={
                "input_tokens": 306,
                "output_tokens": 48,
                "cache_read_input_tokens": 0,
                "cache_creation_input_tokens": 0,
            },
        )
    )
    ctx = PipelineContext(run_id="r1", topic="ashwagandha for stress")
    out = await ExtractStage(AnthropicExtractionClient(_client(rec), MODEL)).run(ctx)
    recorded = out.usage_by_stage["extract"]
    # 306 x $2/M + 48 x $10/M
    assert cost_usd(recorded.model, recorded.usage) == Decimal("0.001092")


# ---------------------------------------------------------------------------
# Factory wiring.
# ---------------------------------------------------------------------------


def test_the_factory_builds_anthropic_clients_with_the_workspace() -> None:
    settings = Settings(
        llm_provider="anthropic",
        anthropic_api_key="sk-ant-test",
        anthropic_workspace_id="wrkspc_01Test",
        extraction_model="claude-sonnet-5",
        synthesis_model="claude-opus-5-5",
    )
    extraction, synthesis = build_generative_clients(settings)
    appraisal = build_appraisal_client(settings)
    assert isinstance(extraction, AnthropicExtractionClient)
    assert isinstance(synthesis, AnthropicSynthesisClient)
    assert isinstance(appraisal, AnthropicAppraisalClient)
    assert synthesis._model == "claude-opus-5-5"
    assert appraisal._model == "claude-opus-5-5", "empty APPRAISAL_MODEL means synthesis"
    assert extraction._client.default_headers["anthropic-workspace-id"] == "wrkspc_01Test"


def test_the_factory_refuses_to_start_without_a_key() -> None:
    settings = Settings(llm_provider="anthropic", anthropic_api_key="")
    with pytest.raises(LLMError, match="ANTHROPIC_API_KEY"):
        build_generative_clients(settings)
    with pytest.raises(LLMError, match="ANTHROPIC_API_KEY"):
        build_appraisal_client(settings)


# ---------------------------------------------------------------------------
# Prices, pinned to the published table (checked 2026-12-03).
# ---------------------------------------------------------------------------

#: platform.claude.com/docs/en/about-claude/pricing, "Model pricing":
#: input, 5-minute cache write, cache hit, output — USD per million tokens.
PUBLISHED = {
    "anthropic/claude-opus-5-5": ("4", "5", "0.20", "20"),
    "anthropic/claude-opus-5": ("5", "6.25", "0.50", "25"),
    "anthropic/claude-sonnet-5-5": ("2", "2.50", "0.10", "10"),
    "anthropic/claude-sonnet-5": ("2", "2.50", "0.20", "10"),
    "anthropic/claude-haiku-5-5": ("0.10", "0.125", "0.01", "0.50"),
    "anthropic/claude-haiku-4-5": ("1", "1.25", "0.10", "5"),
}


@pytest.mark.parametrize("model", sorted(PUBLISHED))
def test_each_anthropic_price_matches_the_published_table(model: str) -> None:
    price = PRICES[model]
    inp, write, read, out = (Decimal(v) for v in PUBLISHED[model])
    assert (price.input, price.cache_write, price.cache_read, price.output) == (
        inp,
        write,
        read,
        out,
    )


def test_every_anthropic_row_is_pinned_here() -> None:
    """A new hosted row must be checked against the page and added above."""
    hosted = {model for model in PRICES if model.startswith("anthropic/")}
    assert hosted == set(PUBLISHED)


def test_the_configured_default_models_are_priced() -> None:
    settings = Settings()
    for model in (settings.extraction_model, settings.synthesis_model):
        assert anthropic_client.qualified(model) in PRICES
