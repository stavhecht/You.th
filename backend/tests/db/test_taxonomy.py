"""The onboarding taxonomy: its seed, its constraints, and its pictures.

Runs on ``youth_test``, not the dev database: it counts the seed, and dev may have
options of its own. **A skipped run verifies none of this.** Everything is rolled back.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest
import sqlalchemy as sa
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.config import get_settings
from app.domain.enums import TaxonomyType
from app.domain.models import TaxonomyItem
from scripts.prune_media import referenced_digests, referencing_texts

URL = os.environ.get("SOCIAL_TEST_DATABASE_URL") or make_url(get_settings().database_url).set(
    database="youth_test"
)
MIGRATION = Path(__file__).parents[2] / "migrations" / "0003_onboarding.sql"


@pytest.fixture
async def session() -> Any:
    engine = create_async_engine(URL)
    try:
        async with engine.connect() as connection:
            await connection.execute(sa.text("SELECT 1 FROM taxonomy_items LIMIT 1"))
    except Exception:
        await engine.dispose()
        pytest.skip(f"no migrated test database at {URL}")
    async with async_sessionmaker(engine, expire_on_commit=False)() as db:
        try:
            yield db
        finally:
            await db.rollback()
    await engine.dispose()


async def _count(db: AsyncSession, table: str) -> int:
    return (await db.execute(sa.text(f"SELECT count(*) FROM {table}"))).scalar_one()


async def test_seeding_again_adds_nothing_and_keeps_edits(session: AsyncSession) -> None:
    before = await _count(session, "taxonomy_items"), await _count(session, "goal_taxonomy_map")
    await session.execute(
        sa.text(
            "UPDATE taxonomy_items SET label = 'Edited', is_active = false"
            " WHERE type = 'topic' AND slug = 'sleep'"
        )
    )
    seed = MIGRATION.read_text().split("\n-- Seed\n")[1].replace("\nCOMMIT;", "")
    raw = await (await session.connection()).get_raw_connection()
    await raw.driver_connection.execute(seed)  # type: ignore[union-attr]

    after = await _count(session, "taxonomy_items"), await _count(session, "goal_taxonomy_map")
    assert after == before
    row = await session.execute(
        sa.text(
            "SELECT label, is_active FROM taxonomy_items"
            " WHERE type = 'topic' AND slug = 'sleep'"
        )
    )
    assert tuple(row.one()) == ("Edited", False)


async def test_the_old_interests_become_areas(session: AsyncSession) -> None:
    ((reader_id,),) = await session.execute(
        sa.text(
            "INSERT INTO readers (email, password_hash, display_name, interests) VALUES"
            " ('old@example.com', 'x', 'Old', '{sleep_recovery,fitness,wellness}') RETURNING id"
        )
    )
    seed = MIGRATION.read_text().split("\n-- Seed\n")[1].replace("\nCOMMIT;", "")
    raw = await (await session.connection()).get_raw_connection()
    await raw.driver_connection.execute(seed)  # type: ignore[union-attr]
    rows = await session.execute(
        sa.text(
            "SELECT slug FROM reader_taxonomy_selections JOIN taxonomy_items ON id = item_id"
            " WHERE reader_id = :r ORDER BY slug"
        ),
        {"r": reader_id},
    )
    assert list(rows.scalars()) == ["fitness", "sleep"]


async def test_the_seed_is_the_whole_quiz(session: AsyncSession) -> None:
    rows = await session.execute(
        sa.text("SELECT type::text, count(*) FROM taxonomy_items GROUP BY type")
    )
    assert dict(rows.all()) == {"topic": 13, "subtopic": 63, "goal": 7, "trend": 8}
    unmatched = await session.scalar(
        sa.text(
            "SELECT count(*) FROM taxonomy_items WHERE numnode("
            "websearch_to_tsquery('english', coalesce(metadata->>'match', ''))) = 0"
        )
    )
    assert unmatched == 0, "every option can match an article"


async def test_every_topic_offers_at_least_two_goals(session: AsyncSession) -> None:
    short = await session.execute(
        sa.text(
            "SELECT t.slug FROM taxonomy_items t"
            " LEFT JOIN goal_taxonomy_map m ON m.item_id = t.id"
            " WHERE t.type = 'topic' GROUP BY t.slug HAVING count(m.goal_id) < 2"
        )
    )
    assert short.scalars().all() == []


async def test_a_goal_linked_to_a_subtopic_is_offered_by_its_topic(
    session: AsyncSession,
) -> None:
    """Otherwise the link could never show: the topic is what offers the goal."""
    stray = await session.execute(
        sa.text(
            "SELECT s.slug FROM goal_taxonomy_map m"
            " JOIN taxonomy_items s ON s.id = m.item_id AND s.type = 'subtopic'"
            " WHERE NOT EXISTS (SELECT 1 FROM goal_taxonomy_map p"
            "   WHERE p.goal_id = m.goal_id AND p.item_id = s.parent_id)"
        )
    )
    assert stray.scalars().all() == []


@pytest.mark.parametrize("parent", [None, "goal", "topic_with_parent"])
async def test_only_a_subtopic_has_a_parent_and_it_is_a_topic(
    session: AsyncSession, parent: str | None
) -> None:
    kind = TaxonomyType.TOPIC if parent == "topic_with_parent" else TaxonomyType.SUBTOPIC
    parent_type = "goal" if parent == "goal" else "topic"
    parent_id = parent and await session.scalar(
        sa.text(f"SELECT id::text FROM taxonomy_items WHERE type = '{parent_type}' LIMIT 1")
    )
    session.add(TaxonomyItem(slug="x", type=kind, label="X", parent_id=parent_id))
    with pytest.raises(IntegrityError):
        await session.flush()


async def test_an_options_picture_is_not_pruned(session: AsyncSession) -> None:
    await session.execute(
        sa.text(
            "UPDATE taxonomy_items SET image = :src WHERE type = 'topic' AND slug = 'sleep'"
        ),
        {"src": f"/api/media/ab/{'c' * 62}.webp"},
    )
    assert "ab" + "c" * 62 in referenced_digests(await referencing_texts(session))


@pytest.mark.parametrize(
    ("slug", "text", "matches"),
    [
        ("longevity", "adults aged 50 to 65", False),
        ("longevity", "supports healthy aging", True),
        ("endurance_running", "phases of the menstrual cycle", False),
        ("endurance_running", "benefits in the long run", False),
        ("fitness", "the model was a good fit", False),
        ("focus_clarity", "this review focuses on zinc concentrations", False),
        ("stress", "reduces oxidative stress", False),
        ("stress", "reduces stress", True),
        ("metabolism", "metabolism of iron", False),
    ],
)
async def test_match_words_survive_stemming(
    session: AsyncSession, slug: str, text: str, matches: bool
) -> None:
    """Postgres matches stems, so a loose word reaches far beyond its subject."""
    found = await session.scalar(
        sa.text(
            "SELECT to_tsvector('english', :text) @@ websearch_to_tsquery("
            "'english', metadata->>'match') FROM taxonomy_items WHERE slug = :slug"
        ),
        {"text": text, "slug": slug},
    )
    assert found is matches
