"""Queue the weekly research run from a scheduler, without HTTP.

    python -m app.research.enqueue      # queues a weekly run; the worker runs it

Production has no n8n. A scheduled task on AWS (EventBridge Scheduler) runs this
once a week as a one-off command with the backend image: on the EC2 host,

    docker compose -f docker-compose.prod.yml --env-file .env.production \\
        run --rm --no-deps backend python -m app.research.enqueue

or the same command as an ECS RunTask override. The serverless deployment calls
``enqueue_weekly`` from its Lambda instead (``serverless/tick.py::weekly_research``).
It lives in ``app/``, not ``scripts/``, because ``scripts/`` is not in the image;
and it writes the queue row directly, so ``/api/automation/*`` can stay closed at
Caddy.

Exit 0 when a run is queued, and also when one is already queued or running:
the run is single-flight, so that is nothing to do, not a failure. Any other
error exits 1 with a traceback, which is what the scheduler's retry and alarm
should see. The social and product runs need none of this: the API's own timer
queues them (``social/schedule.py``).
"""

from __future__ import annotations

import asyncio

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.db import dispose_engine, get_session_factory
from app.domain.enums import ResearchRunMode
from app.domain.models import ResearchRun
from app.research import service
from app.research.contracts import ResearchParams


async def enqueue_weekly(session: AsyncSession, settings: Settings) -> ResearchRun | None:
    """The queued run, or None when one is already queued or running. No commit."""
    try:
        return await service.start_research_run(
            session,
            mode=ResearchRunMode.WEEKLY,
            params=ResearchParams(),
            requested_by=None,
            settings=settings,
        )
    except service.ResearchAlreadyActive:
        return None


async def _main() -> int:
    try:
        async with get_session_factory()() as session:
            run = await enqueue_weekly(session, get_settings())
            await session.commit()
    finally:
        await dispose_engine()
    if run is None:
        print("a research run is already queued or running; nothing queued")
    else:
        print(f"queued weekly research run {run.label} ({run.id})")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(_main()))
