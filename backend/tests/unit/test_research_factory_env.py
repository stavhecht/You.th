"""Dev-only scrapers and non-commercial feeds are never enabled in production."""

from __future__ import annotations

import httpx

from app.config import Settings
from app.research.contracts import ResearchConfig, ResearchParams
from app.research.factory import (
    build_news_provider,
    build_trend_sources,
    build_web_provider,
)
from app.research.trends.sources.rss import InMemoryFeedStore

_PROD_BASE: dict[str, object] = {
    "environment": "production",
    "jwt_secret": "x" * 48,
    "database_url": "postgresql+asyncpg://app:s3cret-enough@db.internal:5432/youth",
    "cors_origins": ["https://you.th"],
    "public_site_url": "https://you.th",
    "contact_notify_to": "editorial@you.th",
    "news_api_key": "",
    "brave_search_api_key": "",
    "youtube_api_key": "",
}


async def test_production_excludes_dev_only_sources_and_scraper_fallbacks() -> None:
    settings = Settings(
        **_PROD_BASE,  # type: ignore[arg-type]
        research_enabled_sources=[
            "google_trends",
            "google_news",
            "rss",
            "gdelt",
            "news",
            "web",
            "youtube",
        ],
        _env_file=None,
    )
    config = ResearchConfig.resolve(settings, ResearchParams())
    async with httpx.AsyncClient() as http:
        assert build_news_provider(settings, http) is None
        assert build_web_provider(settings, http) is None
        sources, unavailable = build_trend_sources(
            settings, http, config, feeds=InMemoryFeedStore()
        )
    names = {s.name for s in sources}
    assert names == {"rss", "gdelt"}
    assert "google_trends" in unavailable
    assert "google_news" in unavailable
    assert "news" in unavailable
    assert "web" in unavailable
    assert "youtube" in unavailable


async def test_development_keeps_dev_only_sources_and_fallbacks() -> None:
    settings = Settings(
        environment="development",
        research_enabled_sources=["google_trends", "google_news", "news", "web"],
        news_api_key="",
        brave_search_api_key="",
        _env_file=None,  # type: ignore[call-arg]
    )
    config = ResearchConfig.resolve(settings, ResearchParams())
    async with httpx.AsyncClient() as http:
        news = build_news_provider(settings, http)
        web = build_web_provider(settings, http)
        sources, unavailable = build_trend_sources(
            settings, http, config, feeds=InMemoryFeedStore()
        )
    assert news is not None and news.name == "duckduckgo_news"
    assert web is not None and web.name == "duckduckgo"
    assert {s.name for s in sources} == {"google_trends", "google_news", "news", "web"}
    assert unavailable == {}
