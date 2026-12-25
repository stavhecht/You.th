"""The onboarding quiz over HTTP: what it offers, what it refuses, what it changes."""

from __future__ import annotations

import io
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
import sqlalchemy as sa
from PIL import Image

from app.domain.enums import Verdict
from scripts.import_option_images import load
from tests.e2e.support import seed_published
from tests.e2e.test_reader_accounts_api import PASSWORD, _signup

URL = "/api/readers/me/onboarding"
FULL = {
    "onboardingVersion": 1,
    "topics": ["sleep", "fitness", "nutrition"],
    "subtopics": ["deep_sleep", "strength_training", "protein_muscle"],
    "goals": ["better_sleep", "physical_performance"],
    "trends": ["magnesium_electrolytes", "creatine"],
}


def _quiz(**answers: Any) -> dict[str, Any]:
    return {"onboardingVersion": 1, **answers}


def _save(client: Any, me: dict[str, str], **answers: Any) -> dict[str, Any]:
    response = client.post(URL, json=_quiz(**answers), headers=me)
    assert response.status_code == 200, response.text
    return response.json()  # type: ignore[no-any-return]


async def _sql(factory: Any, statement: str, **params: Any) -> list[Any]:
    async with factory() as db:
        result = await db.execute(sa.text(statement), params)
        rows = list(result.all()) if result.returns_rows else []
        await db.commit()
        return rows


async def _stored(factory: Any) -> set[str]:
    rows = await _sql(
        factory,
        "SELECT slug FROM reader_taxonomy_selections JOIN taxonomy_items ON id = item_id",
    )
    return {slug for (slug,) in rows}


@pytest.fixture
async def switch_off(factory: Any) -> AsyncIterator[Any]:
    """Switch an option off for one test: the taxonomy outlives the truncate."""

    async def _off(slug: str) -> None:
        await _sql(
            factory, "UPDATE taxonomy_items SET is_active = false WHERE slug = :s", s=slug
        )

    yield _off
    await _sql(factory, "UPDATE taxonomy_items SET is_active = true WHERE NOT is_active")


# --- the quiz ----------------------------------------------------------------


def test_the_config_is_the_whole_quiz(client: Any) -> None:
    response = client.get("/api/onboarding/config")  # signed out: nothing personal in it
    config = response.json()
    assert "max-age" in response.headers["Cache-Control"]
    assert [step["type"] for step in config["steps"]] == ["topic", "subtopic", "goal", "trend"]
    assert [step["max"] for step in config["steps"]] == [5, None, 2, None]
    counts = {key: len(config[key]) for key in ("topics", "subtopics", "goals", "trends")}
    assert counts == {"topics": 13, "subtopics": 63, "goals": 7, "trends": 8}
    assert config["topics"][0] == {"slug": "nutrition", "label": "Nutrition", "image": None}
    sleep = next(goal for goal in config["goals"] if goal["slug"] == "better_sleep")
    assert "sleep" in sleep["topics"] and "deep_sleep" in sleep["subtopics"]


async def test_a_switched_off_topic_takes_its_subtopics(client: Any, switch_off: Any) -> None:
    await switch_off("skincare")
    config = client.get("/api/onboarding/config").json()
    assert "skincare" not in [topic["slug"] for topic in config["topics"]]
    assert "skincare" not in {subtopic["topic"] for subtopic in config["subtopics"]}
    assert all("skincare" not in goal["topics"] for goal in config["goals"])


# --- answering it --------------------------------------------------------------


def test_a_new_reader_is_asked_once(client: Any) -> None:
    me = _signup(client, "new@e2e.test")
    profile = client.get("/api/readers/me", headers=me).json()
    assert profile["onboardingRequired"] is True and profile["personalised"] is False

    saved = _save(client, me, **{k: v for k, v in FULL.items() if k != "onboardingVersion"})
    assert saved["onboardingRequired"] is False and saved["personalised"] is True
    assert client.get("/api/readers/me", headers=me).json() == saved
    answers = client.get(URL, headers=me).json()
    assert {key: set(value) for key, value in answers.items()} == {
        key: set(FULL[key]) for key in answers  # type: ignore[arg-type]
    }


def test_the_snake_case_example_payload_works(client: Any) -> None:
    me = _signup(client, "snake@e2e.test")
    body = {**FULL, "onboarding_version": 1}
    del body["onboardingVersion"]
    assert client.post(URL, json=body, headers=me).status_code == 200


async def test_skipping_remembers_and_deletes_nothing(client: Any, factory: Any) -> None:
    me = _signup(client, "skip@e2e.test")
    skipped = _save(client, me, skipped=True)
    assert skipped["onboardingRequired"] is False and skipped["personalised"] is False
    ((completed,),) = await _sql(factory, "SELECT onboarding_completed_at FROM readers")
    assert completed is None, "skipping is not completing"

    _save(client, me, topics=["sleep"])
    _save(client, me, skipped=True)
    assert client.get(URL, headers=me).json()["topics"] == ["sleep"]


@pytest.mark.parametrize(
    "answers",
    [
        {},  # the first run needs an area
        {"topics": ["astrology"]},
        {"topics": ["creatine"]},  # a trend, not an area
        {"topics": ["sleep", "stress", "recovery", "fitness", "hormones", "skincare"]},
        {"topics": ["sleep"], "subtopics": ["strength_training"]},  # another area's
        {
            "topics": ["sleep"],
            "subtopics": ["falling_asleep", "deep_sleep", "circadian_rhythm", "wind_down"],
        },
        {"topics": ["sleep"], "goals": ["physical_performance"]},  # does not fit sleep
        {"topics": ["sleep"], "goals": ["better_sleep", "energy_focus", "long_term_health"]},
        {"topics": ["sleep"], "skipped": True},
        {"topics": ["x" * 65]},
        {"topics": ["sleep"] * 101},
    ],
)
async def test_a_manipulated_submission_is_refused_whole(
    client: Any, factory: Any, answers: dict[str, Any]
) -> None:
    me = _signup(client, "bad@e2e.test")
    assert client.post(URL, json=_quiz(**answers), headers=me).status_code == 422
    assert await _sql(factory, "SELECT 1 FROM reader_taxonomy_selections") == []
    assert client.get("/api/readers/me", headers=me).json()["onboardingRequired"] is True


async def test_a_switched_off_option_is_refused_and_an_edit_forgets_it(
    client: Any, factory: Any, switch_off: Any
) -> None:
    me = _signup(client, "off@e2e.test")
    _save(client, me, topics=["sleep"], trends=["creatine", "collagen"])
    await switch_off("creatine")
    assert client.get(URL, headers=me).json()["trends"] == ["collagen"]
    refused = client.post(URL, json=_quiz(topics=["sleep"], trends=["creatine"]), headers=me)
    assert refused.status_code == 422
    assert await _stored(factory) == {"sleep", "creatine", "collagen"}
    _save(client, me, topics=["sleep"], trends=["collagen"])
    assert await _stored(factory) == {"sleep", "collagen"}


async def test_a_goal_whose_area_was_switched_off_is_not_offered_back(
    client: Any, switch_off: Any
) -> None:
    """What the server prefills must be something it would accept."""
    me = _signup(client, "orphan@e2e.test")
    _save(client, me, topics=["sleep", "fitness"], goals=["better_sleep", "long_term_health"])
    await switch_off("sleep")
    answers = client.get(URL, headers=me).json()
    assert answers["goals"] == ["long_term_health"]
    _save(client, me, **answers)


def test_other_versions_and_other_people_are_refused(client: Any) -> None:
    me = _signup(client, "one@e2e.test")
    stale = {**FULL, "onboardingVersion": 2}
    assert client.post(URL, json=stale, headers=me).status_code == 409
    assert client.post(URL, json=FULL).status_code == 401
    assert client.get(URL).status_code == 401

    other = _signup(client, "two@e2e.test")
    # A user id in the body is not a thing the request has; it changes nothing.
    client.post(URL, json={**FULL, "userId": "x", "readerId": "x"}, headers=me)
    assert client.get(URL, headers=other).json()["topics"] == []


async def test_an_edit_keeps_what_did_not_change(client: Any, factory: Any) -> None:
    me = _signup(client, "edit@e2e.test", newsletter=True)
    _save(client, me, topics=["sleep"], trends=["creatine"])
    before = dict(
        await _sql(
            factory,
            "SELECT slug, s.updated_at FROM reader_taxonomy_selections s"
            " JOIN taxonomy_items t ON t.id = item_id",
        )
    )
    ((completed,),) = await _sql(factory, "SELECT onboarding_completed_at FROM readers")

    _save(client, me, topics=["sleep", "stress"], trends=["creatine"])
    _save(client, me, topics=["sleep", "stress"], trends=["creatine"])  # a repeat is harmless
    rows = await _sql(
        factory,
        "SELECT slug, s.updated_at, source::text FROM reader_taxonomy_selections s"
        " JOIN taxonomy_items t ON t.id = item_id",
    )
    after = {slug: (when, source) for slug, when, source in rows}
    assert after["creatine"] == (before["creatine"], "onboarding"), "the trend keeps fading"
    assert after["stress"][1] == "explicit_edit" and len(after) == 3
    assert await _sql(factory, "SELECT onboarding_completed_at, newsletter FROM readers") == [
        (completed, True)
    ]


async def test_clearing_deletes_every_answer_even_a_switched_off_one(
    client: Any, factory: Any, switch_off: Any
) -> None:
    """The privacy page promises it, and the answers can hint at someone's health."""
    me = _signup(client, "clear@e2e.test")
    picked = _save(client, me, topics=["hormones", "sleep"], subtopics=["menopause_support"])
    assert picked["personalised"] is True
    await switch_off("hormones")
    assert _save(client, me)["personalised"] is False
    assert await _stored(factory) == set()


def test_the_export_carries_the_preferences(client: Any) -> None:
    me = _signup(client, "export@e2e.test")
    _save(client, me, topics=["hormones"])
    preferences = client.get("/api/readers/me/export", headers=me).json()["content_preferences"]
    assert [(row["type"], row["label"]) for row in preferences] == [("topic", "Hormones")]


async def test_deleting_the_account_deletes_the_answers(client: Any, factory: Any) -> None:
    me = _signup(client, "erase@e2e.test")
    _save(client, me, topics=["hormones"], trends=["creatine"])
    gone = client.request("DELETE", "/api/readers/me", headers=me, json={"password": PASSWORD})
    assert gone.status_code == 204, gone.text
    assert await _sql(factory, "SELECT 1 FROM reader_taxonomy_selections") == []


# --- the feed ------------------------------------------------------------------

HEADLINES = {
    "creatine": "Creatine and muscle strength",
    "sleep": "Sleep quality and insomnia",
    "teeth": "Fluoride and dental caries",
    "gut": "Dietary fiber and the gut microbiome",
}


@pytest.fixture
async def slugs(factory: Any, reviewer: str) -> dict[str, str]:
    """Four published articles, oldest first, so newest-first is a known order."""
    found = {}
    for number, (name, headline) in enumerate(HEADLINES.items()):
        _, found[name] = await seed_published(
            factory, reviewer, headline=headline, verdict=Verdict.WEAK
        )
        await _sql(
            factory,
            "UPDATE articles SET published_at = :at WHERE slug = :slug",
            at=datetime(2026, 1, 1, tzinfo=UTC) + timedelta(days=number),
            slug=found[name],
        )
    return found


def _order(
    client: Any, me: dict[str, str], slugs: dict[str, str], **params: Any
) -> list[str]:
    names = {slug: name for name, slug in slugs.items()}
    items = client.get("/api/feed", headers=me, params=params).json()["items"]
    return [names[item["slug"]] for item in items]


async def test_picks_order_the_feed_and_change_nothing_else(
    client: Any, slugs: dict[str, str]
) -> None:
    me = _signup(client, "feed@e2e.test")
    assert _order(client, me, slugs) == ["gut", "teeth", "sleep", "creatine"]
    # creatine: trend 1.5 + topic 1.0; sleep: subtopic 2.0.
    _save(
        client, me, topics=["sleep", "fitness"], subtopics=["deep_sleep"], trends=["creatine"]
    )
    assert _order(client, me, slugs) == ["creatine", "sleep", "gut", "teeth"]
    assert _order(client, me, slugs, personalise=False) == ["gut", "teeth", "sleep", "creatine"]

    plain = client.get("/api/feed").json()["items"]
    mine = client.get("/api/feed", headers=me).json()["items"]
    assert sorted(mine, key=str) == sorted(plain, key=str), "same cards, same verdicts"
    article = f"/api/articles/{slugs['creatine']}"
    assert client.get(article, headers=me).json() == client.get(article).json()


def test_a_readers_order_is_never_cached_publicly_and_never_reaches_search(
    client: Any, slugs: dict[str, str]
) -> None:
    me = _signup(client, "cache@e2e.test")
    _save(client, me, topics=["sleep"], trends=["creatine"])
    assert "public" in client.get("/api/feed").headers["Cache-Control"]
    mine = client.get("/api/feed", headers=me)
    assert "public" not in mine.headers.get("Cache-Control", "")

    search = {"q": "sleep or creatine or fiber", "limit": 1}
    plain = client.get("/api/feed", params=search).json()
    assert plain["items"] and plain["nextCursor"]
    assert client.get("/api/feed", params=search, headers=me).json() == plain


async def test_a_switched_off_pick_stops_ordering_the_feed(
    client: Any, slugs: dict[str, str], switch_off: Any
) -> None:
    """Kept in case it returns, but it must not act while the reader cannot see it."""
    me = _signup(client, "hidden@e2e.test")
    _save(client, me, topics=["sleep"], subtopics=["deep_sleep"], trends=["creatine"])
    await switch_off("sleep")
    await switch_off("creatine")
    assert client.get("/api/readers/me", headers=me).json()["personalised"] is False
    assert _order(client, me, slugs) == ["gut", "teeth", "sleep", "creatine"]


@pytest.mark.parametrize("broken", ['{"subjects": null}', '{"match": null}'])
async def test_a_badly_edited_option_costs_its_match_not_the_feed(
    client: Any, factory: Any, slugs: dict[str, str], broken: str
) -> None:
    me = _signup(client, "broken@e2e.test")
    _save(client, me, topics=["nutrition", "sleep"])
    ((saved,),) = await _sql(
        factory, "SELECT metadata::text FROM taxonomy_items WHERE slug = 'nutrition'"
    )
    write = "UPDATE taxonomy_items SET metadata = CAST(:m AS jsonb) WHERE slug = 'nutrition'"
    try:
        await _sql(factory, write, m=broken)
        assert client.get("/api/readers/me", headers=me).status_code == 200
        assert _order(client, me, slugs)[0] == "sleep"
    finally:
        await _sql(factory, write, m=saved)


async def test_a_faded_trend_ranks_lower(
    client: Any, factory: Any, slugs: dict[str, str]
) -> None:
    me = _signup(client, "fade@e2e.test")
    _save(client, me, topics=["sleep"], trends=["creatine"])
    assert _order(client, me, slugs)[:2] == ["creatine", "sleep"]  # 1.5 against 1.0
    await _sql(
        factory,
        "UPDATE reader_taxonomy_selections SET updated_at = now() - interval '30 days'",
    )
    assert _order(client, me, slugs)[:2] == ["sleep", "creatine"]  # 0.75 against 1.0


async def test_related_picks_do_not_add_up(client: Any, slugs: dict[str, str]) -> None:
    """Three matching sleep subtopics are one interest in sleep, not three."""
    me = _signup(client, "double@e2e.test")
    _save(
        client,
        me,
        topics=["sleep", "supplements"],
        subtopics=["deep_sleep", "falling_asleep", "workout_supplements"],
        trends=["creatine"],
    )
    # sleep: best of 1, 2, 2 = 2.0. creatine: 2.0 + 1.5 = 3.5.
    assert _order(client, me, slugs)[:2] == ["creatine", "sleep"]


async def test_a_goal_strengthens_a_match_and_never_makes_one(
    client: Any, factory: Any, slugs: dict[str, str]
) -> None:
    claims = {"sleep": ["improves sleep quality"], "teeth": ["improves sleep"]}
    for name, claim in claims.items():
        await _sql(
            factory,
            "UPDATE articles SET target_claims = :c WHERE slug = :s",
            c=claim,
            s=slugs[name],
        )
    me = _signup(client, "goal@e2e.test")
    _save(client, me, topics=["sleep", "gut_health", "stress"])
    assert _order(client, me, slugs) == ["gut", "sleep", "teeth", "creatine"]
    _save(client, me, topics=["sleep", "gut_health", "stress"], goals=["better_sleep"])
    assert _order(client, me, slugs) == ["sleep", "gut", "teeth", "creatine"]


async def test_paging_a_personalised_feed_repeats_and_loses_nothing(
    client: Any, factory: Any, slugs: dict[str, str]
) -> None:
    me = _signup(client, "pages@e2e.test")
    _save(client, me, topics=["sleep", "gut_health"], trends=["creatine"])
    whole = [item["slug"] for item in client.get("/api/feed", headers=me).json()["items"]]
    seen: list[str] = []
    cursor = None
    while True:
        params = {"limit": 1} | ({"cursor": cursor} if cursor else {})
        page = client.get("/api/feed", headers=me, params=params).json()
        seen += [item["slug"] for item in page["items"]]
        cursor = page["nextCursor"]
        if cursor is None:
            break
    assert seen == whole and len(set(seen)) == 4


# --- pictures --------------------------------------------------------------------


async def test_a_picture_too_big_to_open_is_skipped(
    factory: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    Image.new("RGB", (800, 600)).save(tmp_path / "topic-sleep.png")
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 1000)
    async with factory() as db:
        count, notes = await load(db, tmp_path)
        await db.rollback()
    assert count == 0 and notes[0].startswith("skipped topic-sleep.png")


async def test_pictures_load_from_a_folder(client: Any, factory: Any, tmp_path: Path) -> None:
    Image.new("RGB", (1600, 900), "teal").save(tmp_path / "goal-energy_focus.jpg")
    Image.new("RGBA", (100, 100), (0, 0, 0, 0)).save(tmp_path / "topic-sleep.png")
    Image.new("RGB", (800, 600)).save(tmp_path / "topic-astrology.png")
    (tmp_path / "trend-creatine.jpg").write_text("not a picture")
    try:
        async with factory() as db:
            count, notes = await load(db, tmp_path)
            await db.commit()
        assert count == 2
        said = "\n".join(notes)
        assert "topic-astrology.png: no option" in said and "trend-creatine.jpg" in said
        assert "topic-sleep.png is smaller" in said and "89 options have no picture" in said

        goals = client.get("/api/onboarding/config").json()["goals"]
        src = next(goal["image"] for goal in goals if goal["slug"] == "energy_focus")
        served = client.get(src)
        assert served.headers["content-type"] == "image/webp"
        assert Image.open(io.BytesIO(served.content)).size == (800, 600)

        ((see_through,),) = await _sql(
            factory, "SELECT image FROM taxonomy_items WHERE type = 'topic' AND slug = 'sleep'"
        )
        pixel = Image.open(io.BytesIO(client.get(see_through).content)).getpixel((5, 5))
        assert pixel == (255, 255, 255), "transparent becomes white, not black"
    finally:
        await _sql(factory, "UPDATE taxonomy_items SET image = NULL")
