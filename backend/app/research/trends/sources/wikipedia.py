"""Wikipedia pageviews: how many people looked a subject up, day by day. No key.

Two requests per topic. Wikipedia's own page search names the article for the
topic's subject, then the Wikimedia Pageviews API gives that article's daily
views by people (agent ``user``: crawlers and declared bots are left out).
Allowed in production, unlike the Google Trends scraper it stands in for: the
data is CC0 1.0 (Analytics API access policy, checked 2026-12-20), and the API
asks for a ``User-Agent`` naming the client and a contact (``PUBLIC_SITE_URL``),
three or fewer concurrent requests, and at most 200 a minute for such a client
(``WIKIPEDIA_RPS`` is 2 a second).

Pageviews are a proxy for interest, not a measure of it: they count readers
of one article in one language edition, and a subject an article does not
name has no reading at all. That case is an empty series, which the graph
leaves unrecorded: "no article" is not "nobody looked".

* **The article must name the subject.** Search is fuzzy: "step count" can
  rank an unrelated page first. Words match whole, or by stem (``same_word``:
  "gut microbiome" finds "Gut microbiota", 2026-12-20; "creatine" never
  "Creatinine"). A title naming every
  subject word wins; otherwise one word may be missing if the subject's first
  word is there ("magnesium supplements" → "Magnesium", but never "magnesium
  for sleep" → "Sleep apnea"). Disambiguation pages are skipped.
* **Days are filled to the last day the API answered, not to today.** The
  API publishes a day some hours after it ends; filling to today would read
  yesterday's missing day as zero views, a collapse.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any
from urllib.parse import quote

from app.research.normalize import _FILLER, normalize_query, singular
from app.research.providers.base import ProviderUnavailable
from app.research.trends.contracts import (
    Capability,
    DailySeries,
    SourceBatch,
    SourceQuery,
    SourceType,
)
from app.research.trends.sources.base import check_status, unavailable
from app.retrieval.throttle import HttpClient

SEARCH_URL = "https://{lang}.wikipedia.org/w/rest.php/v1/search/page"
VIEWS_URL = (
    "https://wikimedia.org/api/rest_v1/metrics/pageviews/per-article/"
    "{lang}.wikipedia/all-access/user/{article}/daily/{start}/{end}"
)
#: Search hits considered for one subject.
SEARCH_LIMIT = 5
_DISAMBIGUATION = ("disambiguation", "topics referred to by the same term")


class WikipediaSource:
    name = "wikipedia"
    source_type = SourceType.SEARCH
    capabilities = frozenset({Capability.VOLUME})

    def __init__(self, http: HttpClient, *, contact: str) -> None:
        self.http = http
        self._headers = {
            "User-Agent": f"You.th/0.1 (trend research; +{contact})",
            "Accept": "application/json",
        }

    async def search(self, query: SourceQuery) -> SourceBatch:  # pragma: no cover
        raise ProviderUnavailable("wikipedia answers volume only")

    async def volume(self, query: SourceQuery) -> DailySeries:
        """Daily views of the subject's article; empty when no article names it."""
        subject = query.terms[0] if query.terms else query.text
        lang = (query.language or "en").lower()
        article = await self._article(subject, lang)
        if article is None:
            return DailySeries(source=self.name, query=subject, dates=[], values=[])
        url = VIEWS_URL.format(
            lang=lang,
            article=quote(article, safe=""),
            start=query.since.strftime("%Y%m%d"),
            end=query.until.strftime("%Y%m%d"),
        )
        payload = await self._get(url, None, f"wikipedia views of {article!r}", missing_ok=True)
        views: dict[date, float] = {}
        for item in payload.get("items") or []:
            if not isinstance(item, dict):
                continue
            stamp, count = item.get("timestamp"), item.get("views")
            if isinstance(stamp, str) and len(stamp) >= 8 and isinstance(count, int | float):
                try:
                    day = datetime.strptime(stamp[:8], "%Y%m%d").date()
                except ValueError:
                    continue
                views[day] = float(count)
        if not views:
            return DailySeries(source=self.name, query=article, dates=[], values=[])
        start, end = query.since.date(), max(views)
        span = [start + timedelta(days=n) for n in range((end - start).days + 1)]
        values = [views.get(d, 0.0) for d in span]
        return DailySeries(source=self.name, query=article, dates=span, values=values)

    async def _article(self, subject: str, lang: str) -> str | None:
        words = content_words(subject)
        if not words:
            return None
        payload = await self._get(
            SEARCH_URL.format(lang=lang),
            {"q": subject, "limit": str(SEARCH_LIMIT)},
            f"wikipedia search for {subject!r}",
        )
        titles: list[tuple[str, str]] = []
        for page in payload.get("pages") or []:
            if not isinstance(page, dict) or not isinstance(page.get("key"), str):
                continue
            description = str(page.get("description") or "").lower()
            if any(marker in description for marker in _DISAMBIGUATION):
                continue
            title = f"{page.get('title') or ''} {page.get('matched_title') or ''}"
            titles.append((str(page["key"]), title))
        for strict in (True, False):
            for key, title in titles:
                if names_subject(words, title, strict=strict):
                    return key
        return None

    async def _get(
        self, url: str, params: dict[str, str] | None, what: str, *, missing_ok: bool = False
    ) -> dict[str, Any]:
        try:
            response = await self.http.get(url, params=params, headers=self._headers)
        except Exception as exc:
            raise unavailable(exc, what) from exc
        # The Pageviews API answers 404 for an article with no views in the span.
        if missing_ok and response.status_code == 404:
            return {}
        check_status(response, what)
        try:
            payload = response.json()
        except ValueError as exc:
            raise ProviderUnavailable(f"{what}: non-JSON response") from exc
        if not isinstance(payload, dict):
            raise ProviderUnavailable(f"{what}: unexpected JSON")
        return payload


def content_words(text: str) -> list[str]:
    """The text's content words, in order, singular."""
    return [singular(w) for w in normalize_query(text).split() if w not in _FILLER]


def same_word(a: str, b: str) -> bool:
    """Equal, or one stem: the same first six letters and lengths within one.

    "microbiome" is "microbiota"; "creatine" is not "creatinine".
    """
    return a == b or (len(a) >= 6 and a[:6] == b[:6] and abs(len(a) - len(b)) <= 1)


def names_subject(words: list[str], title: str, *, strict: bool = True) -> bool:
    """Every subject word in the title; loosely, all but one with the first among them."""
    have = content_words(title)
    found = [any(same_word(w, h) for h in have) for w in words]
    if strict or len(words) < 2:
        return all(found)
    return found[0] and found.count(False) <= 1
