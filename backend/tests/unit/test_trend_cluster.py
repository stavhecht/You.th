"""After triage: what a candidate may count as coverage, and what is no topic at all."""

from __future__ import annotations

import uuid

from app.research.contracts import CandidateTopic, Category
from app.research.normalize import is_not_a_topic
from app.research.trends.cluster import attribute, too_broad


def _candidate(
    subject: str, outcome: str = "", queries: list[str] | None = None
) -> CandidateTopic:
    return CandidateTopic(
        topic_id=str(uuid.uuid4()),
        canonical_topic=f"{subject} {outcome}".strip(),
        category=Category.SUPPLEMENTS,
        subject=subject,
        outcome=outcome,
        queries=queries or [subject],
    )


def test_a_query_triage_grouped_wrongly_does_not_count_as_coverage() -> None:
    """Measured: "coneflower for immune support" was handed a phrase about carbs."""
    coneflower = _candidate(
        "coneflower", "immune support", ["coneflower supplement", "echinacea immune", "carbs"]
    )
    items = {"coneflower supplement": {1, 2}, "echinacea immune": {3}, "carbs": {4, 5}}
    ignored = attribute([coneflower], items)
    assert coneflower.item_ids == [1, 2, 3]  # "immune" shares a word with the outcome
    assert ignored == 1
    assert "carbs" in coneflower.queries  # kept as triage grouped it, not counted


def test_a_bare_category_is_too_broad_and_an_angle_is_not() -> None:
    seeds = frozenset({"protein", "strength training"})
    assert too_broad(_candidate("protein"), seeds)
    assert too_broad(_candidate("strength training"), seeds)
    assert too_broad(_candidate("weight loss"), seeds)
    assert too_broad(_candidate("mobility"), seeds)
    assert not too_broad(_candidate("protein", "older adults"), seeds)
    assert not too_broad(_candidate("creatine"), frozenset())
    assert not too_broad(_candidate("heart attack"), seeds)


def test_an_outcome_that_names_nothing_does_not_rescue_a_category() -> None:
    """Measured 2026-12-20/21: these led production-mode rankings."""
    for subject, outcome in [
        ("disease", ""),
        ("disease", "health conditions"),
        ("drug", "health improvement"),
        ("treatment", "health improvement"),
        ("health care", "prevention"),
        ("women's health", ""),
        ("health screening", "early detection"),
        ("diet", "risk reduction"),
        ("fitness community", "connection"),
        ("fitness challenge", "motivation"),
        ("tips", ""),  # filler alone
        ("disease", "tips"),  # filler does not rescue
    ]:
        assert too_broad(_candidate(subject, outcome), frozenset()), (subject, outcome)


def test_a_named_thing_stays_whatever_its_outcome() -> None:
    for subject, outcome in [
        ("heart disease", "prevention"),  # "heart" qualifies "disease"; "health" never does
        ("type 2 diabetes", "management"),
        ("menopause", ""),
        ("testosterone", "fertility"),
        ("gut microbiome", "health"),
        ("cognitive decline", "early detection"),
        ("vitamin d", ""),
        ("exercise", "dementia risk reduction"),  # a broad subject, a named outcome
        ("back", "pain relief"),
    ]:
        assert not too_broad(_candidate(subject, outcome), frozenset()), (subject, outcome)


def test_products_and_shops_are_shopping_intent() -> None:
    assert is_not_a_topic("running shoes")
    assert is_not_a_topic("supplement store near me")
    assert is_not_a_topic("best creatine brands")
    assert not is_not_a_topic("barefoot running and knee pain")


def test_the_score_and_the_breadth_check_name_the_same_categories() -> None:
    """``metrics.specific_subject`` had its own, narrower list: "disease" passed it."""
    from app.research.trends.metrics import specific_subject

    for subject in ("disease", "women's health", "supplements", "news", "sleep", "tips"):
        assert not specific_subject(subject, frozenset()), subject
    for subject in ("creatine", "heart disease", "zone 2 training", "GLP-1"):
        assert specific_subject(subject, frozenset()), subject
