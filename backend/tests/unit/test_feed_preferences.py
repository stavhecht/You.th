"""What a reader picked orders the feed, and never touches the evidence."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy.dialects import postgresql

from app.domain.enums import Subject, TaxonomyType
from app.services.feed import _decode_cursor, _encode_cursor, _preference_score
from app.services.onboarding import ReaderPick

NOW = datetime(2026, 12, 25, tzinfo=UTC)
APP = Path(__file__).parents[2] / "app"


def _pick(kind: TaxonomyType, weight: float = 1.0, **extra: object) -> ReaderPick:
    return ReaderPick(
        type=kind, match="sleep", subjects=(), weight=weight, picked_at=NOW, **extra  # type: ignore[arg-type]
    )


def test_the_score_never_reads_the_evidence() -> None:
    """The content-integrity rule: curiosity says nothing about how good a study is."""
    picks = [_pick(kind) for kind in TaxonomyType]
    picks.append(ReaderPick(TaxonomyType.TOPIC, "diet", (Subject.NUTRITION,), 1.0, NOW))
    sql = str(_preference_score(picks, NOW).compile(dialect=postgresql.dialect()))
    columns = set(re.findall(r"articles\.(\w+)", sql))
    assert columns == {"search_document", "subject", "target_claims"}


@pytest.mark.parametrize("package", ["evidence", "pipeline", "retrieval", "llm"])
def test_nothing_that_judges_evidence_reads_preferences(package: str) -> None:
    for path in (APP / package).rglob("*.py"):
        source = path.read_text()
        assert "services.onboarding" not in source, path
        assert "TaxonomySelection" not in source, path


def test_a_trend_halves_at_its_half_life_and_a_topic_does_not_fade() -> None:
    later = NOW + timedelta(days=30)
    trend = _pick(TaxonomyType.TREND, 1.5, half_life_days=30.0)
    assert trend.weight_at(NOW) == 1.5
    assert trend.weight_at(later) == pytest.approx(0.75)
    assert trend.weight_at(NOW - timedelta(days=5)) == 1.5  # clock skew never adds
    # Still ticked a year later, so it still counts.
    assert trend.weight_at(NOW + timedelta(days=365)) == pytest.approx(0.75)
    assert _pick(TaxonomyType.TOPIC).weight_at(later) == 1.0


def test_the_cursor_carries_the_moment_the_page_was_scored() -> None:
    article = "00000000-0000-0000-0000-000000000001"
    cursor = _encode_cursor(-250_000, NOW, article, NOW)
    assert _decode_cursor(cursor) == (-250_000, NOW, article, NOW)
    assert _decode_cursor(_encode_cursor(0, NOW, article))[3] is None


@pytest.mark.parametrize("tier", [2**31, -(2**31), 10**30])
def test_a_cursor_with_an_impossible_score_is_malformed(tier: int) -> None:
    with pytest.raises(ValueError):
        _decode_cursor(_encode_cursor(tier, NOW, "00000000-0000-0000-0000-000000000001"))


def test_a_cursor_with_a_zoneless_time_is_malformed() -> None:
    article = "00000000-0000-0000-0000-000000000001"
    with pytest.raises(ValueError):
        _decode_cursor(_encode_cursor(0, NOW, article, datetime(2026, 1, 1)))
