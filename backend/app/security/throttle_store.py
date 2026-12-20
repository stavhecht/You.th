"""Throttle state in Postgres, shared by every API process.

The serverless deployment runs the API on Lambda, where each warm container is
its own process: the in-memory throttles would give every container a fresh
budget, and a cold start would clear it. The Postgres throttles in
``login_throttle.py`` and ``spend_throttle.py`` keep the same per-key state here
and run the same logic on it.

Every write is its own transaction, apart from the request's: a failed login
rolls the request back, and the failure must still count. Rows are locked in key
order, so two requests touching the same two keys cannot deadlock.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.models import ThrottleState

#: Every budget's window, block and decay is an hour or two at most.
IDLE_ROWS_EXPIRE = timedelta(days=1)


async def load(
    session: AsyncSession, scope: str, keys: list[str], *, lock: bool
) -> dict[str, dict[str, Any]]:
    """The stored state of each key that has some. ``lock`` creates missing rows
    and holds every row until the transaction ends, for a read-modify-write."""
    keys = sorted(set(keys))
    if lock:
        await session.execute(
            insert(ThrottleState)
            .values([{"scope": scope, "key": key, "state": {}} for key in keys])
            .on_conflict_do_nothing()
        )
    query = (
        select(ThrottleState.key, ThrottleState.state)
        .where(ThrottleState.scope == scope, ThrottleState.key.in_(keys))
        .order_by(ThrottleState.key)
    )
    if lock:
        query = query.with_for_update()
    rows = (await session.execute(query)).all()
    return {key: state for key, state in rows if state}


async def save(
    session: AsyncSession, scope: str, states: dict[str, dict[str, Any] | None]
) -> None:
    """Write each key's new state; None deletes the row (a cleared key)."""
    now = datetime.now(UTC)
    for key, state in states.items():
        where = (ThrottleState.scope == scope) & (ThrottleState.key == key)
        if state is None:
            await session.execute(delete(ThrottleState).where(where))
        else:
            await session.execute(
                update(ThrottleState).where(where).values(state=state, updated_at=now)
            )


async def prune(session: AsyncSession, *, now: datetime) -> int:
    """Delete rows idle longer than any budget remembers. Commits nothing."""
    result = await session.execute(
        delete(ThrottleState).where(ThrottleState.updated_at < now - IDLE_ROWS_EXPIRE)
    )
    return int(getattr(result, "rowcount", 0) or 0)
