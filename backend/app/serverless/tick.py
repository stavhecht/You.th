"""What the compose API's timer and worker sweep do, on a schedule.

EventBridge Scheduler invokes the API's Lambda with ``{"tick": true}`` every few
minutes, and with ``{"job": "weekly_research"}`` once a week
(``lambda_api.handler``). Each tick queues the collection runs that are due
(the same ``enqueue_due`` the compose timer calls), applies the two
retention rules that must hold in weeks with no work (YouTube items, idle
throttle rows), and starts the worker if anything is waiting for one.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

from app.config import Settings
from app.db import get_session_factory
from app.pipeline.runner import has_pending_work
from app.research import service as research_service
from app.research.enqueue import enqueue_weekly
from app.security import throttle_store
from app.serverless.launch import start_worker
from app.social.schedule import enqueue_due, scheduled_intervals

logger = logging.getLogger(__name__)


async def tick(settings: Settings) -> dict[str, Any]:
    factory = get_session_factory()
    now = datetime.now(UTC)
    async with factory() as session:
        queued = await enqueue_due(session, now=now, intervals=scheduled_intervals(settings))
        throttle_rows = await throttle_store.prune(session, now=now)
        await session.commit()
    youtube_rows = await research_service.prune_youtube_items(factory)
    async with factory() as session:
        pending = await has_pending_work(session, now)
    started = await start_worker(settings) if pending else False
    summary = {
        "queued": [kind.value for kind in queued],
        "pending": pending,
        "worker_started": started,
        "throttle_rows_pruned": throttle_rows,
        "youtube_rows_stripped": youtube_rows,
    }
    logger.info("tick: %s", summary)
    return summary


async def weekly_research(settings: Settings) -> dict[str, Any]:
    """The weekly research run, on its own schedule (n8n's job in development)."""
    async with get_session_factory()() as session:
        run = await enqueue_weekly(session, settings)
        await session.commit()
    started = await start_worker(settings) if run is not None else False
    summary = {"queued": run is not None, "worker_started": started}
    logger.info("weekly research: %s", summary)
    return summary
