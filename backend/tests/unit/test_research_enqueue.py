"""The scheduler's command: a weekly run, and an active run is not an error."""

from __future__ import annotations

from typing import Any

import pytest

from app.config import Settings
from app.domain.enums import ResearchRunMode
from app.research import enqueue, service


async def test_queues_a_weekly_run_with_default_params(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    async def fake_start(session: object, **kwargs: Any) -> str:
        seen.update(kwargs)
        return "run"

    monkeypatch.setattr(service, "start_research_run", fake_start)
    assert await enqueue.enqueue_weekly(object(), Settings(_env_file=None)) == "run"  # type: ignore[arg-type]
    assert seen["mode"] is ResearchRunMode.WEEKLY
    assert seen["requested_by"] is None
    assert seen["params"].model_dump(exclude_none=True) == {}


async def test_a_run_already_active_is_nothing_to_do(monkeypatch: pytest.MonkeyPatch) -> None:
    async def busy(session: object, **kwargs: Any) -> None:
        raise service.ResearchAlreadyActive("a research run is already running")

    monkeypatch.setattr(service, "start_research_run", busy)
    assert await enqueue.enqueue_weekly(object(), Settings(_env_file=None)) is None  # type: ignore[arg-type]
