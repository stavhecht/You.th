"""Database engine and session factory.

The SQL migration in ``migrations/`` is the source of truth for schema. The ORM
models mirror it for query convenience; they do not define it. When the two
disagree, the migration wins.
"""

from __future__ import annotations

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

from app.config import get_settings

_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None


def create_engine(
    database_url: str, *, echo: bool = False, pooled: bool = True
) -> AsyncEngine:
    """Build the asyncpg engine.

    ``pool_pre_ping`` matters more than usual here: the pipeline worker holds
    connections idle between runs, and managed Postgres will drop them.

    ``pooled=False`` (the serverless deployment) opens a connection per session.
    A Lambda container is frozen between requests, so pooled connections die
    under it, and every concurrent container holding a pool of fifteen would
    exhaust a small RDS instance's connection limit.

    ``hide_parameters`` keeps bound values (addresses, password hashes) out of
    error text. ``DB_ECHO`` exists to show them, so it turns that off.
    """
    if not pooled:
        return create_async_engine(
            database_url, echo=echo, hide_parameters=not echo, poolclass=NullPool
        )
    return create_async_engine(
        database_url,
        echo=echo,
        hide_parameters=not echo,
        pool_pre_ping=True,
        pool_size=10,
        max_overflow=5,
    )


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """``expire_on_commit=False`` so returned objects stay usable after commit."""
    return async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)


#: Set on a session that queued work for the worker. In the serverless
#: deployment the API's request session starts the worker after it commits
#: (``api/deps.py::get_session``); everywhere else it is never read.
QUEUED_WORK = "queued_work"


def note_queued_work(session: AsyncSession) -> None:
    session.info[QUEUED_WORK] = True


def get_engine() -> AsyncEngine:
    global _engine
    if _engine is None:
        settings = get_settings()
        _engine = create_engine(
            settings.database_url,
            echo=settings.db_echo,
            pooled=settings.deployment == "server",
        )
    return _engine


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    global _session_factory
    if _session_factory is None:
        _session_factory = create_session_factory(get_engine())
    return _session_factory


@asynccontextmanager
async def session_scope() -> AsyncGenerator[AsyncSession]:
    """Transactional scope for non-request callers (the worker, scripts)."""
    factory = get_session_factory()
    async with factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


async def dispose_engine() -> None:
    """Close the pool. Called on application shutdown."""
    global _engine, _session_factory
    if _engine is not None:
        await _engine.dispose()
    _engine = None
    _session_factory = None
