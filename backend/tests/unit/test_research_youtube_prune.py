"""YouTube items are stripped from stored research JSON; everything else stays."""

from __future__ import annotations

from app.research.service import without_youtube_items

VIDEO = {"source_name": "youtube", "source_type": "video", "url": "https://youtu.be/x"}
FEED = {"source_name": "rss", "source_type": "feed", "url": "https://example.com/a"}


def test_youtube_items_go_wherever_they_sit_and_the_rest_stays() -> None:
    stored = {
        "supporting_sources": [VIDEO, FEED],
        "trend": {"topics": [{"supporting_sources": [FEED, VIDEO], "label": "Creatine"}]},
        # A count keyed by source carries no url: not an item, kept.
        "provider_status": [{"source_name": "youtube", "items": 12}],
    }
    assert without_youtube_items(stored) == {
        "supporting_sources": [FEED],
        "trend": {"topics": [{"supporting_sources": [FEED], "label": "Creatine"}]},
        "provider_status": [{"source_name": "youtube", "items": 12}],
    }


def test_nothing_to_strip_is_returned_equal() -> None:
    assert without_youtube_items({"a": [FEED], "b": None}) == {"a": [FEED], "b": None}
