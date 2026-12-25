"""The serverless deployment's shared state, against Postgres.

Two throttle instances on one database stand for two Lambda containers: what
one counts the other must see, or each container is a fresh budget. Also the
worker lock that keeps two ECS tasks from running at once, and the tick's
pending-work check. Runs on ``TEST_DATABASE_URL`` (a database migrated through
0002); skips without one, and a skipped run verifies none of this.
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import delete, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.config import get_settings
from app.domain.enums import RunStatus
from app.domain.models import CollectionRun, PipelineRun, ThrottleState
from app.pipeline.runner import has_pending_work
from app.security import throttle_store
from app.security.login_throttle import IP_BUDGET, PostgresLoginThrottle
from app.security.spend_throttle import Budget, PostgresSpendThrottle

DATABASE_URL = os.environ.get("TEST_DATABASE_URL") or get_settings().database_url
SCOPE = "test_shared_throttle"


@pytest.fixture
async def factory() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(DATABASE_URL, poolclass=NullPool)
    try:
        async with engine.connect() as connection:
            await connection.execute(text("SELECT 1 FROM throttle_state LIMIT 1"))
    except Exception:
        await engine.dispose()
        pytest.skip(f"no database with throttle_state at {DATABASE_URL}")
    made = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    yield made
    async with made() as session:
        mine = ThrottleState.scope.like(f"{SCOPE}%")
        await session.execute(delete(ThrottleState).where(mine))
        await session.commit()
    await engine.dispose()


async def test_failures_counted_by_one_container_block_the_other(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    first = PostgresLoginThrottle(SCOPE, factory)
    second = PostgresLoginThrottle(SCOPE, factory)

    for _ in range(IP_BUDGET.max_failures):
        await first.record_failure(ip="203.0.113.9", email="a@example.com")

    wait = await second.retry_after(ip="203.0.113.9", email="b@example.com")
    assert wait is not None and wait > 0


async def test_a_success_clears_both_rows(factory: async_sessionmaker[AsyncSession]) -> None:
    throttle = PostgresLoginThrottle(SCOPE, factory)
    await throttle.record_failure(ip="203.0.113.10", email="c@example.com")
    await throttle.record_success(ip="203.0.113.10", email="c@example.com")

    async with factory() as session:
        rows = await session.scalar(
            select(func.count()).select_from(ThrottleState).where(ThrottleState.scope == SCOPE)
        )
    assert rows == 0


async def test_throttles_with_different_scopes_do_not_share_a_budget(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    """The five login throttles are apart on purpose (backend/CLAUDE.md)."""
    login = PostgresLoginThrottle(SCOPE, factory)
    contact = PostgresLoginThrottle(f"{SCOPE}_contact", factory)
    for _ in range(IP_BUDGET.max_failures):
        await login.record_failure(ip="203.0.113.11", email="d@example.com")

    assert await contact.retry_after(ip="203.0.113.11", email="d@example.com") is None


async def test_spending_is_shared_across_containers(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    budget = Budget(max_events=2, window=timedelta(minutes=10))
    first = PostgresSpendThrottle(SCOPE, factory, budget)
    second = PostgresSpendThrottle(SCOPE, factory, budget)

    await first.record("reviewer-1", 2)

    assert await second.retry_after("reviewer-1") is not None
    assert await second.retry_after("reviewer-2") is None


async def test_the_tick_prunes_only_idle_rows(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    throttle = PostgresLoginThrottle(SCOPE, factory)
    await throttle.record_failure(ip="203.0.113.12", email="e@example.com")

    async with factory() as session:
        assert await throttle_store.prune(session, now=datetime.now(UTC)) == 0
        later = datetime.now(UTC) + timedelta(days=2)
        assert await throttle_store.prune(session, now=later) >= 2
        await session.rollback()  # leave other tests' rows alone


async def test_a_second_worker_cannot_take_the_lock() -> None:
    """An advisory lock takes no table, so this runs on whatever DATABASE_URL names."""
    from app.pipeline import runner

    async with runner.sole_worker() as first, runner.sole_worker() as second:
        assert (first, second) == (True, False)
    async with runner.sole_worker() as again:
        assert again is True  # released when the first worker ended
    from app.db import dispose_engine

    await dispose_engine()


async def test_pending_work_is_what_the_tick_starts_a_worker_for(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    """A wrong query here leaves work waiting with no worker to start it."""
    now = datetime.now(UTC)
    async with factory() as session:
        # The database is shared with other suites: retire their live rows,
        # inside this transaction only.
        for table in ("pipeline_runs", "research_runs", "collection_runs"):
            await session.execute(
                text(f"UPDATE {table} SET status = 'failed' "
                     "WHERE status IN ('queued', 'running')")
            )
        assert await has_pending_work(session, now) is False

        waiting = PipelineRun(
            topic="retry", status=RunStatus.QUEUED, next_attempt_at=now + timedelta(minutes=5)
        )
        session.add(waiting)
        await session.flush()
        assert await has_pending_work(session, now) is False, "still in its backoff"
        assert await has_pending_work(session, now + timedelta(minutes=6)), "backoff over"

        waiting.status = RunStatus.RUNNING  # stranded: only a worker's sweep recovers it
        await session.flush()
        assert await has_pending_work(session, now)

        waiting.status = RunStatus.FAILED
        session.add(CollectionRun(label="pending-work-test", kind="social_daily"))
        await session.flush()
        assert await has_pending_work(session, now)
        await session.rollback()
