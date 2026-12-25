"""Personal Configuration: the onboarding quiz, and what each reader picked.

The quiz is rows in ``taxonomy_items`` plus the questions below, so a label, a
picture or an option changes without a frontend release. The same submission
serves the first run after signup and later edits from the account page.

What is picked orders the feed (``ReaderPick`` -> ``services/feed.py``) and does
nothing else. Nothing under ``evidence/`` or ``pipeline/`` reads it: what a reader
is curious about cannot change how strong a study is.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.config import get_settings
from app.domain.enums import SelectionSource, Subject, TaxonomyType
from app.domain.models import (
    GoalTaxonomyMap,
    Reader,
    ReaderTaxonomySelection,
    TaxonomyItem,
)
from app.services.reader import ReaderError

logger = logging.getLogger(__name__)

#: Raise it to ask every reader again. Changing the taxonomy does not need that.
ONBOARDING_VERSION = 1

MIN_TOPICS = 1
MAX_TOPICS = 5
MAX_SUBTOPICS_PER_TOPIC = 3
MAX_GOALS = 2

#: ``min`` is what Continue needs; a step with ``skippable`` also shows Skip.
STEPS: tuple[dict[str, Any], ...] = (
    {
        "type": TaxonomyType.TOPIC,
        "question": "Which areas interest you most?",
        "hint": f"Choose up to {MAX_TOPICS}.",
        "min": MIN_TOPICS,
        "max": MAX_TOPICS,
        "max_per_topic": None,
        "skippable": False,
    },
    {
        "type": TaxonomyType.SUBTOPIC,
        "question": (
            "Within the areas you selected, what are you most interested in focusing on?"
        ),
        "hint": f"Choose up to {MAX_SUBTOPICS_PER_TOPIC} in each area.",
        "min": 0,
        "max": None,
        "max_per_topic": MAX_SUBTOPICS_PER_TOPIC,
        "skippable": True,
    },
    {
        "type": TaxonomyType.GOAL,
        "question": "What result is most important for you to achieve right now?",
        "hint": f"Choose up to {MAX_GOALS}.",
        "min": 0,
        "max": MAX_GOALS,
        "max_per_topic": None,
        "skippable": False,
    },
    {
        "type": TaxonomyType.TREND,
        "question": "Which of these topics are you especially curious about right now?",
        "hint": "Choose as many as you like.",
        "min": 0,
        "max": None,
        "max_per_topic": None,
        "skippable": True,
    },
)


class InvalidSelection(ValueError):
    """The submitted options break a rule of the quiz. Surfaces as HTTP 422."""


@dataclass(frozen=True, slots=True)
class ReaderPick:
    """One selection as the feed's ordering needs it."""

    type: TaxonomyType
    #: ``websearch_to_tsquery`` text.
    match: str
    subjects: tuple[Subject, ...]
    #: Configured weight times the row's own. A goal's is a boost, not a score.
    weight: float
    picked_at: datetime
    #: None: does not fade.
    half_life_days: float | None = None

    def weight_at(self, moment: datetime) -> float:
        if self.half_life_days is None:
            return self.weight
        days = max(0.0, (moment - self.picked_at).total_seconds() / 86_400)
        # Never below half: the reader still sees it ticked, so it has to still count.
        return float(self.weight * max(0.5, 0.5 ** (days / self.half_life_days)))


def onboarding_required(reader: Reader) -> bool:
    return reader.onboarding_version is None or reader.onboarding_version < ONBOARDING_VERSION


class OnboardingService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    # --- the quiz ---------------------------------------------------------

    async def _offered(self) -> list[TaxonomyItem]:
        """Active options in display order. A switched-off topic takes its subtopics."""
        parent = aliased(TaxonomyItem)
        rows = await self._session.scalars(
            select(TaxonomyItem)
            .outerjoin(parent, parent.id == TaxonomyItem.parent_id)
            .where(TaxonomyItem.is_active, func.coalesce(parent.is_active, True))
            .order_by(TaxonomyItem.sort_order, TaxonomyItem.slug)
        )
        return list(rows)

    async def _goal_links(self) -> dict[str, set[str]]:
        """``{goal id: ids of the topics and subtopics linked to it}``."""
        rows = await self._session.execute(
            select(GoalTaxonomyMap.goal_id, GoalTaxonomyMap.item_id)
        )
        links: dict[str, set[str]] = {}
        for goal_id, item_id in rows.all():
            links.setdefault(goal_id, set()).add(item_id)
        return links

    async def config(self) -> dict[str, Any]:
        items = await self._offered()
        links = await self._goal_links()
        by_id = {item.id: item for item in items}

        def options(kind: TaxonomyType) -> list[dict[str, Any]]:
            return [
                {"slug": item.slug, "label": item.label, "image": item.image, "id": item.id}
                for item in items
                if item.type is kind
            ]

        def linked(goal_id: str, kind: TaxonomyType) -> list[str]:
            linked_items = (by_id.get(item_id) for item_id in links.get(goal_id, ()))
            return sorted(item.slug for item in linked_items if item and item.type is kind)

        return {
            "version": ONBOARDING_VERSION,
            "steps": list(STEPS),
            "topics": options(TaxonomyType.TOPIC),
            "subtopics": [
                option | {"topic": by_id[parent_id].slug}
                for option in options(TaxonomyType.SUBTOPIC)
                if (parent_id := by_id[option["id"]].parent_id)
            ],
            "goals": [
                option
                | {
                    "topics": linked(option["id"], TaxonomyType.TOPIC),
                    "subtopics": linked(option["id"], TaxonomyType.SUBTOPIC),
                }
                for option in options(TaxonomyType.GOAL)
            ],
            "trends": options(TaxonomyType.TREND),
        }

    # --- one reader -------------------------------------------------------

    async def selections(self, reader_id: str) -> dict[str, list[str]]:
        """What this reader picked, for prefilling.

        Switched-off options are left out, and so is a goal that only fitted a
        switched-off area: ``submit`` would refuse it, and the reader could not see
        what to change.
        """
        picked = set(
            await self._session.scalars(
                select(ReaderTaxonomySelection.item_id).where(
                    ReaderTaxonomySelection.reader_id == reader_id
                )
            )
        )
        result: dict[str, list[str]] = {f"{kind}s": [] for kind in TaxonomyType}
        shown = [item for item in await self._offered() if item.id in picked]
        topics = {item.id for item in shown if item.type is TaxonomyType.TOPIC}
        links = await self._goal_links()
        for item in shown:
            if item.type is not TaxonomyType.GOAL or links.get(item.id, set()) & topics:
                result[f"{item.type}s"].append(item.slug)
        return result

    async def submit(
        self,
        reader_id: str,
        *,
        version: int,
        topics: Sequence[str] = (),
        subtopics: Sequence[str] = (),
        goals: Sequence[str] = (),
        trends: Sequence[str] = (),
        skipped: bool = False,
    ) -> Reader:
        """Save the whole quiz, the first time or as an edit. Safe to repeat.

        Skipping records that the reader was asked and touches no selection.
        Otherwise the lists replace everything picked before, switched-off options
        included: a hidden answer kept after "Clear my answers" would break the
        privacy page's promise. A selection that has not changed keeps its row, and
        with it the date a trend fades from.

        Raises:
            ReaderError: the quiz changed version since the client loaded it (409).
            InvalidSelection: an unknown option, a broken link or limit (422).
        """
        if version != ONBOARDING_VERSION:
            raise ReaderError("the questions have changed; reload and try again")

        # Locked, so a double press saves twice in a row rather than racing.
        reader = await self._session.scalar(
            select(Reader)
            .where(Reader.id == reader_id, Reader.is_active.is_(True))
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if reader is None:
            raise ReaderError("no such reader")

        first_time = onboarding_required(reader)
        if not skipped:
            chosen = self._resolve(
                await self._offered(),
                await self._goal_links(),
                {
                    TaxonomyType.TOPIC: topics,
                    TaxonomyType.SUBTOPIC: subtopics,
                    TaxonomyType.GOAL: goals,
                    TaxonomyType.TREND: trends,
                },
            )
            # An edit may clear everything: that is how personalisation is turned off.
            if first_time and len(topics) < MIN_TOPICS:
                raise InvalidSelection(f"choose at least {MIN_TOPICS} area")
            await self._replace(
                reader_id,
                chosen=chosen,
                source=(
                    SelectionSource.ONBOARDING if first_time else SelectionSource.EXPLICIT_EDIT
                ),
            )
            if topics and (first_time or reader.onboarding_completed_at is None):
                reader.onboarding_completed_at = datetime.now(UTC)
        reader.onboarding_version = ONBOARDING_VERSION
        await self._session.flush()
        logger.info("reader %s %s onboarding", reader_id, "skipped" if skipped else "saved")
        return reader

    @staticmethod
    def _resolve(
        offered: list[TaxonomyItem],
        goal_links: dict[str, set[str]],
        submitted: dict[TaxonomyType, Sequence[str]],
    ) -> set[str]:
        """Slugs to ids, checking every rule the client is also meant to keep."""
        by_slug = {(item.type, item.slug): item for item in offered}
        chosen: dict[TaxonomyType, list[TaxonomyItem]] = {}
        for kind, slugs in submitted.items():
            chosen[kind] = []
            for slug in dict.fromkeys(slugs):
                item = by_slug.get((kind, slug))
                if item is None:
                    raise InvalidSelection(f"unknown {kind}: {slug}")
                chosen[kind].append(item)

        topic_ids = {item.id for item in chosen[TaxonomyType.TOPIC]}
        if len(topic_ids) > MAX_TOPICS:
            raise InvalidSelection(f"choose at most {MAX_TOPICS} areas")

        per_topic: dict[str | None, int] = {}
        for item in chosen[TaxonomyType.SUBTOPIC]:
            if item.parent_id not in topic_ids:
                raise InvalidSelection(f"{item.slug} belongs to an area that is not selected")
            per_topic[item.parent_id] = per_topic.get(item.parent_id, 0) + 1
        if any(count > MAX_SUBTOPICS_PER_TOPIC for count in per_topic.values()):
            raise InvalidSelection(
                f"choose at most {MAX_SUBTOPICS_PER_TOPIC} subtopics in each area"
            )

        if len(chosen[TaxonomyType.GOAL]) > MAX_GOALS:
            raise InvalidSelection(f"choose at most {MAX_GOALS} goals")
        for item in chosen[TaxonomyType.GOAL]:
            if not goal_links.get(item.id, set()) & topic_ids:
                raise InvalidSelection(f"{item.slug} does not fit the selected areas")

        return {item.id for items in chosen.values() for item in items}

    async def _replace(
        self, reader_id: str, *, chosen: set[str], source: SelectionSource
    ) -> None:
        current = set(
            await self._session.scalars(
                select(ReaderTaxonomySelection.item_id).where(
                    ReaderTaxonomySelection.reader_id == reader_id
                )
            )
        )
        if removed := current - chosen:
            await self._session.execute(
                delete(ReaderTaxonomySelection).where(
                    ReaderTaxonomySelection.reader_id == reader_id,
                    ReaderTaxonomySelection.item_id.in_(removed),
                )
            )
        self._session.add_all(
            ReaderTaxonomySelection(reader_id=reader_id, item_id=item_id, source=source)
            for item_id in chosen - current
        )

    async def picks(self, reader_id: str) -> list[ReaderPick]:
        """The active selections, weighted, for ``FeedService.page``.

        Empty when nothing picked can order a feed: goals only strengthen a match.
        """
        settings = get_settings()
        weights = {
            TaxonomyType.TOPIC: settings.feed_topic_weight,
            TaxonomyType.SUBTOPIC: settings.feed_subtopic_weight,
            TaxonomyType.TREND: settings.feed_trend_weight,
            TaxonomyType.GOAL: settings.feed_goal_boost,
        }
        parent = aliased(TaxonomyItem)
        rows = await self._session.execute(
            select(TaxonomyItem, ReaderTaxonomySelection)
            .join(ReaderTaxonomySelection, ReaderTaxonomySelection.item_id == TaxonomyItem.id)
            .outerjoin(parent, parent.id == TaxonomyItem.parent_id)
            .where(
                ReaderTaxonomySelection.reader_id == reader_id,
                TaxonomyItem.is_active,
                func.coalesce(parent.is_active, True),
            )
        )
        picks = [
            ReaderPick(
                type=item.type,
                match=str(item.details.get("match") or ""),
                # A mistake in a hand-edited row costs that match, not the whole feed.
                subjects=tuple(
                    Subject(name)
                    for name in item.details.get("subjects") or ()
                    if name in Subject
                ),
                weight=weights[item.type] * selection.weight,
                picked_at=selection.updated_at,
                half_life_days=(
                    settings.feed_trend_half_life_days
                    if item.type is TaxonomyType.TREND
                    else None
                ),
            )
            for item, selection in rows.all()
        ]
        return picks if any(pick.type is not TaxonomyType.GOAL for pick in picks) else []
