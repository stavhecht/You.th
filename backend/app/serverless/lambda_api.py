"""The Lambda handler: the FastAPI app through Mangum, and the scheduled tick.

``lifespan="off"``: the app's lifespan starts the compose deployment's timer,
which a frozen Lambda container cannot run; the tick replaces it. Mangum
returns a response only after its background tasks, so an email queued with
``BackgroundTasks`` is sent before the invocation ends rather than lost to the
freeze (``api/deps.py::answer_in_equal_time`` keeps that from timing accounts).

Mangum keeps one event loop for the container's life, frozen between
invocations, so the tick runs on it too (``asyncio.run`` would close it under
Mangum). No connection outlives a session: the serverless deployment does not
pool them (``db.py``), since a frozen container's connections go stale.
"""

from __future__ import annotations

import asyncio
from typing import Any

from mangum import Mangum

from app.config import get_settings
from app.main import app
from app.serverless.tick import tick, weekly_research

_http = Mangum(app, lifespan="off")


def handler(event: dict[str, Any], context: Any) -> Any:
    """A schedule's event (``tick``, ``job``) or an API Gateway request."""
    if event.get("tick"):
        return asyncio.get_event_loop().run_until_complete(tick(get_settings()))
    if event.get("job") == "weekly_research":
        return asyncio.get_event_loop().run_until_complete(weekly_research(get_settings()))
    return _http(event, context)
