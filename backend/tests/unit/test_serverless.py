"""The serverless deployment's code paths, without AWS.

What each test pins, in the order the request meets it: the client IP Mangum
hands the rate limits, email sent before the Lambda returns, the equal-time
forgot-password answer, the worker started after the commit and only once, the
drain worker exiting, and Claude and Titan through Bedrock over stubbed
transports. None of this has met a real AWS response.
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Annotated, Any

import httpx
import pytest
from anthropic import AsyncAnthropicBedrockMantle
from fastapi import BackgroundTasks, Depends, FastAPI
from mangum import Mangum
from sqlalchemy.pool import NullPool

from app.api import deps
from app.config import Settings
from app.db import QUEUED_WORK, create_engine
from app.llm import pricing
from app.llm.anthropic_client import AnthropicExtractionClient, qualified
from app.llm.base import TokenUsage
from app.llm.embeddings.base import EmbeddingError
from app.llm.embeddings.bedrock import TITAN_DIMENSION, BedrockEmbeddingProvider
from app.llm.factory import build_generative_clients, hosted_transport
from app.serverless import launch
from scripts.migrate import to_asyncpg_dsn
from tests.unit.test_anthropic_client import EXTRACTION_IN, GOOD_EXTRACTION, Recorder, _message

SERVERLESS = {
    "deployment": "serverless",
    "worker_ecs_cluster": "youth",
    "worker_ecs_task_definition": "youth-worker",
    "worker_ecs_subnets": ["subnet-a", "subnet-b"],
    "worker_ecs_security_groups": ["sg-worker"],
}


def _settings(**overrides: Any) -> Settings:
    return Settings(_env_file=None, **overrides)  # type: ignore[call-arg]


def _http_api_event(path: str, *, source_ip: str, headers: dict[str, str]) -> dict[str, Any]:
    """An API Gateway HTTP API (payload 2.0) event, as Lambda receives it."""
    return {
        "version": "2.0",
        "routeKey": "$default",
        "rawPath": path,
        "rawQueryString": "",
        "headers": {"host": "api.example.com", **headers},
        "requestContext": {
            "http": {
                "method": "GET",
                "path": path,
                "protocol": "HTTP/1.1",
                "sourceIp": source_ip,
            },
            "domainName": "api.example.com",
            "stage": "$default",
        },
        "isBase64Encoded": False,
    }


# --- the request ---------------------------------------------------------------


def test_a_forged_forwarded_for_does_not_change_the_client_ip_on_lambda() -> None:
    """The rate limits key on ``client_ip``. On Lambda it must be API Gateway's
    source address, which the caller cannot set; the header is theirs to forge."""
    app = FastAPI()

    @app.get("/ip")
    async def ip(value: Annotated[str, Depends(deps.client_ip)]) -> dict[str, str]:
        return {"ip": value}

    event = _http_api_event(
        "/ip", source_ip="198.51.100.7", headers={"x-forwarded-for": "10.9.9.9"}
    )
    response = Mangum(app, lifespan="off")(event, SimpleNamespace())

    assert json.loads(response["body"]) == {"ip": "198.51.100.7"}


def test_background_email_is_sent_before_the_lambda_returns() -> None:
    """A frozen container runs nothing after the response. Mangum must finish the
    background tasks first, or every contact and reset email is silently lost."""
    sent: list[str] = []
    app = FastAPI()

    @app.get("/mail")
    async def mail(background: BackgroundTasks) -> dict[str, str]:
        async def send() -> None:
            sent.append("reset link")

        background.add_task(send)
        return {"status": "queued"}

    Mangum(app, lifespan="off")(
        _http_api_event("/mail", source_ip="198.51.100.7", headers={}), SimpleNamespace()
    )

    assert sent == ["reset link"]


def test_forgot_password_answers_in_equal_time_only_when_serverless() -> None:
    server, serverless = BackgroundTasks(), BackgroundTasks()
    deps.answer_in_equal_time(server, _settings(), started=0.0)
    deps.answer_in_equal_time(serverless, _settings(**SERVERLESS), started=0.0)

    assert server.tasks == []
    assert len(serverless.tasks) == 1


async def test_the_worker_is_started_after_the_commit_not_before(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Started before the commit, the worker could find nothing and exit, and the
    run would wait for the next tick."""
    order: list[str] = []

    class _Session:
        def __init__(self) -> None:
            self.info: dict[str, Any] = {}

        async def __aenter__(self) -> _Session:
            return self

        async def __aexit__(self, *_: Any) -> None:
            order.append("closed")

        async def commit(self) -> None:
            order.append("commit")

        async def rollback(self) -> None:
            order.append("rollback")

    async def _start(_settings: Settings) -> bool:
        order.append("start worker")
        return True

    monkeypatch.setattr(deps, "get_session_factory", lambda: _Session)
    monkeypatch.setattr(deps, "start_worker", _start)

    sessions = deps.get_session()
    session = await anext(sessions)
    session.info[QUEUED_WORK] = True
    with pytest.raises(StopAsyncIteration):
        await anext(sessions)

    assert order == ["commit", "closed", "start worker"]


async def test_a_request_that_queued_nothing_starts_no_worker(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started: list[bool] = []

    class _Session:
        def __init__(self) -> None:
            self.info: dict[str, Any] = {}

        async def __aenter__(self) -> _Session:
            return self

        async def __aexit__(self, *_: Any) -> None:
            return None

        async def commit(self) -> None:
            return None

    async def _start(_settings: Settings) -> bool:
        started.append(True)
        return True

    monkeypatch.setattr(deps, "get_session_factory", lambda: _Session)
    monkeypatch.setattr(deps, "start_worker", _start)

    async for _session in deps.get_session():
        pass

    assert started == []


# --- starting the worker ---------------------------------------------------------


class _FakeEcs:
    def __init__(self, running: list[str], failures: list[Any] | None = None) -> None:
        self._running = running
        self._failures = failures or []
        self.runs: list[dict[str, Any]] = []

    def list_tasks(self, **kwargs: Any) -> dict[str, Any]:
        assert kwargs == {
            "cluster": "youth",
            "family": "youth-worker",
            "desiredStatus": "RUNNING",
        }
        return {"taskArns": self._running}

    def run_task(self, **kwargs: Any) -> dict[str, Any]:
        self.runs.append(kwargs)
        return {"tasks": [{}], "failures": self._failures}


def _fake_boto3(monkeypatch: pytest.MonkeyPatch, ecs: _FakeEcs) -> None:
    import boto3

    monkeypatch.setattr(boto3, "client", lambda service, region_name: ecs)


async def test_the_compose_deployment_never_starts_a_task(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ecs = _FakeEcs(running=[])
    _fake_boto3(monkeypatch, ecs)

    assert await launch.start_worker(_settings()) is False
    assert ecs.runs == []


async def test_a_worker_is_started_in_the_private_subnets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ecs = _FakeEcs(running=[])
    _fake_boto3(monkeypatch, ecs)

    assert await launch.start_worker(_settings(**SERVERLESS)) is True
    assert ecs.runs[0]["networkConfiguration"]["awsvpcConfiguration"] == {
        "subnets": ["subnet-a", "subnet-b"],
        "securityGroups": ["sg-worker"],
        "assignPublicIp": "DISABLED",
    }


async def test_a_running_worker_is_not_started_twice(monkeypatch: pytest.MonkeyPatch) -> None:
    ecs = _FakeEcs(running=["arn:aws:ecs:task/1"])
    _fake_boto3(monkeypatch, ecs)

    assert await launch.start_worker(_settings(**SERVERLESS)) is False
    assert ecs.runs == []


async def test_a_refused_start_is_logged_not_raised(monkeypatch: pytest.MonkeyPatch) -> None:
    """The request that queued the run has committed; failing it now would tell
    the reviewer their run was lost when the next tick will start it."""
    _fake_boto3(monkeypatch, _FakeEcs(running=[], failures=[{"reason": "RESOURCE:MEMORY"}]))

    assert await launch.start_worker(_settings(**SERVERLESS)) is False


def test_serverless_settings_refuse_to_start_without_the_worker_task() -> None:
    with pytest.raises(ValueError, match="WORKER_ECS_CLUSTER"):
        _settings(deployment="serverless")


def test_serverless_opens_a_connection_per_session() -> None:
    url = "postgresql+asyncpg://youth:youth@localhost:5433/youth"
    assert isinstance(create_engine(url, pooled=False).pool, NullPool)
    assert not isinstance(create_engine(url).pool, NullPool)


# --- the Lambda handler and the drain worker -----------------------------------------


def test_the_scheduled_event_runs_the_tick_not_the_api(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.serverless import lambda_api

    async def _tick(_settings: Settings) -> dict[str, Any]:
        return {"ticked": True}

    monkeypatch.setattr(lambda_api, "tick", _tick)

    assert lambda_api.handler({"tick": True}, SimpleNamespace()) == {"ticked": True}


async def test_a_draining_worker_exits_when_nothing_is_left(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.pipeline import runner

    async def _nothing(*_: Any, **__: Any) -> None:
        return None

    async def _zero(_factory: Any) -> int:
        return 0

    worker = runner.PipelineWorker(drain=True)
    for name in ("_recover_stale_runs", "_claim_research_run", "_claim_next_run"):
        monkeypatch.setattr(worker, name, _nothing)
    monkeypatch.setattr(worker, "_claim_collection_run", _nothing)
    monkeypatch.setattr(runner.research_service, "prune_youtube_items", _zero)
    monkeypatch.setattr(runner, "get_session_factory", lambda: None)

    await worker.run_forever()  # returns instead of polling forever


# --- Claude and Titan through Bedrock ------------------------------------------------


def test_bedrock_is_a_hosted_transport_with_no_api_key() -> None:
    transport = hosted_transport(_settings(llm_provider="bedrock", aws_region="eu-central-1"))
    assert isinstance(transport, AsyncAnthropicBedrockMantle)
    assert hosted_transport(_settings(llm_provider="ollama")) is None


def test_a_bedrock_model_id_is_priced_as_the_model_it_names() -> None:
    assert qualified("anthropic.claude-sonnet-5-5") == "anthropic/claude-sonnet-5-5"
    usage = TokenUsage(input_tokens=1_000_000, output_tokens=0)
    assert pricing.cost_usd(qualified("anthropic.claude-sonnet-5-5"), usage) is not None


async def test_extraction_through_bedrock_sends_the_bedrock_model_id() -> None:
    """The real SDK over a stubbed transport, as ``test_anthropic_client`` does for
    the Anthropic API. ``skip_auth`` stands in for the task role's signature."""
    recorder = Recorder(_message(json.dumps(GOOD_EXTRACTION)))
    client = AsyncAnthropicBedrockMantle(
        aws_region="us-east-1",
        skip_auth=True,
        max_retries=0,
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(recorder)),
    )

    result = await AnthropicExtractionClient(client, "anthropic.claude-sonnet-5-5").extract(
        EXTRACTION_IN
    )

    assert result.output.product == "ashwagandha"
    assert recorder.body()["model"] == "anthropic.claude-sonnet-5-5"
    assert recorder.requests[0].url.path.endswith("/v1/messages")
    assert result.model == "anthropic/claude-sonnet-5-5"


def test_the_pipeline_builds_on_bedrock() -> None:
    extraction, synthesis = build_generative_clients(_settings(llm_provider="bedrock"))
    assert type(extraction).__name__ == "AnthropicExtractionClient"
    assert type(synthesis).__name__ == "AnthropicSynthesisClient"


async def test_the_labelling_calls_use_the_light_model_on_a_hosted_provider(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Reader, topic questions and triage used to do nothing on the hosted path."""
    from app.intel import reader
    from app.llm import anthropic_client

    seen: list[str] = []

    async def _call(_client: Any, *, model: str, **_: Any) -> Any:
        seen.append(model)
        return SimpleNamespace(output="answer")

    monkeypatch.setattr(anthropic_client, "structured_call", _call)
    call = reader.model_call(
        _settings(llm_provider="bedrock", light_model="anthropic.claude-haiku-5-5"),
        "text reading",
        reader.ReaderOutput,
        max_tokens=100,
    )

    assert call is not None
    assert await call("system", "user") == "answer"
    assert seen == ["anthropic.claude-haiku-5-5"]


async def test_triage_runs_on_a_hosted_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.research import triage

    seen: list[str] = []

    async def _call(_client: Any, *, model: str, call: str, **_: Any) -> Any:
        seen.append(f"{call}:{model}")
        return SimpleNamespace(output=triage.TriageOutput(topics=[]))

    monkeypatch.setattr(triage, "structured_call", _call)
    client = triage.HostedTriageClient(object(), "anthropic.claude-haiku-5-5")  # type: ignore[arg-type]
    await client._ask("queries")

    assert seen == ["research triage:anthropic.claude-haiku-5-5"]


class _FakeBedrockRuntime:
    def __init__(
        self, vector: list[float] | None = None, error: Exception | None = None
    ) -> None:
        self._vector = vector
        self._error = error
        self.bodies: list[dict[str, Any]] = []

    def invoke_model(self, *, modelId: str, body: str) -> dict[str, Any]:
        self.bodies.append({"modelId": modelId, **json.loads(body)})
        if self._error is not None:
            raise self._error
        payload = json.dumps({"embedding": self._vector, "inputTextTokenCount": 3})
        return {"body": SimpleNamespace(read=lambda: payload.encode())}


async def test_titan_embeds_at_the_columns_width_normalised() -> None:
    runtime = _FakeBedrockRuntime(vector=[0.5] * TITAN_DIMENSION)
    provider = BedrockEmbeddingProvider(runtime)

    vectors = await provider.embed_documents(["first abstract", "second abstract"])

    assert [len(v) for v in vectors] == [TITAN_DIMENSION, TITAN_DIMENSION]
    assert runtime.bodies[0] == {
        "modelId": "amazon.titan-embed-text-v2:0",
        "inputText": "first abstract",
        "dimensions": 1024,
        "normalize": True,
    }
    assert provider.model_id == "bedrock/amazon.titan-embed-text-v2:0"


async def test_a_wrong_width_or_an_aws_error_is_an_embedding_error() -> None:
    from botocore.exceptions import ClientError

    with pytest.raises(EmbeddingError, match="dimensions"):
        await BedrockEmbeddingProvider(_FakeBedrockRuntime(vector=[0.1] * 512)).embed_query("x")
    denied = ClientError({"Error": {"Code": "AccessDeniedException"}}, "InvokeModel")
    with pytest.raises(EmbeddingError, match="AccessDenied"):
        await BedrockEmbeddingProvider(_FakeBedrockRuntime(error=denied)).embed_query("x")


def test_the_migration_dsn_asks_for_tls_in_a_form_asyncpg_reads() -> None:
    """In a DSN, asyncpg sends ``ssl=require`` to Postgres as a setting, which
    refuses it; ``sslmode`` is the DSN's own parameter."""
    rds = "postgresql+asyncpg://youth:pw@db.example:5432/youth?ssl=require"
    assert to_asyncpg_dsn(rds) == "postgresql://youth:pw@db.example:5432/youth?sslmode=require"
    local = "postgresql+asyncpg://youth:youth@localhost:5433/youth"
    assert to_asyncpg_dsn(local) == "postgresql://youth:youth@localhost:5433/youth"
