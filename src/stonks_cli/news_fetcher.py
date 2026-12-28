"""yfinance-backed news fetcher for the ``feed`` command."""

import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

import yfinance as yf

from stonks_cli.yf_session import yf_session

logger = logging.getLogger(__name__)

# Shared by all calls: under yfinance each new thread opens its own curl
# handle and SQLite connection, which are only closed when the garbage
# collector runs.  A pool per call leaked a set of them on every refresh,
# and a TUI left open for days ran out of file descriptors.
_EXECUTOR = ThreadPoolExecutor(max_workers=10, thread_name_prefix="stonks-news")


@dataclass
class NewsItem:
    headline: str
    source: str
    published_at: str  # formatted local time
    url: str
    timestamp: int = field(default=0, compare=False)
    symbol: str = field(default="", compare=False)


class NewsFetcher:
    """Fetches the latest company news for a symbol via yfinance."""

    _MAX_ITEMS = 10
    _MAX_ITEM_AGE = timedelta(days=3)
    _SEARCH_NEWS_COUNT = 20

    @classmethod
    def _is_recent(cls, item: "NewsItem") -> bool:
        """Return True when the article timestamp is recent enough to display."""
        if item.timestamp <= 0:
            return False
        cutoff = datetime.now().astimezone() - cls._MAX_ITEM_AGE
        return item.timestamp >= int(cutoff.timestamp())

    @staticmethod
    def _parse_item(raw: dict) -> "NewsItem | None":
        content = raw.get("content", {})
        if not isinstance(content, dict):
            return None
        headline = (content.get("title") or "").strip()
        if not headline:
            return None
        url = (
            (content.get("canonicalUrl") or {}).get("url")
            or (content.get("clickThroughUrl") or {}).get("url")
            or ""
        ).strip()
        source = ((content.get("provider") or {}).get("displayName") or "").strip()
        pub_date = content.get("pubDate") or ""
        ts = 0
        published = "N/A"
        if pub_date:
            try:
                dt = datetime.fromisoformat(pub_date.replace("Z", "+00:00"))
                ts = int(dt.timestamp())
                published = dt.astimezone().strftime("%b %d %H:%M")
            except (ValueError, OSError):
                pass
        return NewsItem(
            headline=headline,
            source=source,
            published_at=published,
            url=url,
            timestamp=ts,
        )

    @staticmethod
    def _parse_search_item(raw: dict) -> "NewsItem | None":
        """Parse an article from ``yf.Search().news``, a flat dict."""
        headline = (raw.get("title") or "").strip()
        if not headline:
            return None
        ts = raw.get("providerPublishTime")
        published = "N/A"
        if isinstance(ts, int) and ts > 0:
            try:
                dt = datetime.fromtimestamp(ts, tz=timezone.utc)
                published = dt.astimezone().strftime("%b %d %H:%M")
            except (ValueError, OSError, OverflowError):
                ts = 0
        else:
            ts = 0
        return NewsItem(
            headline=headline,
            source=(raw.get("publisher") or "").strip(),
            published_at=published,
            url=(raw.get("link") or "").strip(),
            timestamp=ts,
        )

    def _search_news(self, symbol: str) -> list["NewsItem | None"]:
        """Fall back to Yahoo's search API when ``Ticker.news`` has nothing.

        Many symbols, such as most European ETFs, have no ticker news, and
        the ticker news endpoint itself has broken before (yfinance issue
        #3004).  Search still returns news, but also articles that only
        mention the query text, so keep the ones Yahoo tags with *symbol*.
        Raises if the request fails; :meth:`fetch` decides what to report.
        """
        raw_list = (
            yf.Search(
                symbol,
                max_results=0,
                news_count=self._SEARCH_NEWS_COUNT,
                lists_count=0,
                include_cb=False,
                recommended=0,
                session=yf_session(),
            ).news
            or []
        )
        return [
            self._parse_search_item(raw)
            for raw in raw_list
            if symbol in (raw.get("relatedTickers") or [])
        ]

    def _ticker_news(self, symbol: str) -> list["NewsItem | None"]:
        """Return ``Ticker.news`` parsed; raises if the request fails."""
        return [
            self._parse_item(raw)
            for raw in yf.Ticker(symbol, session=yf_session()).news or []
        ]

    def fetch(self, symbol: str, limit: int | None = None) -> list["NewsItem"]:
        limit = self._MAX_ITEMS if limit is None else limit
        symbol = symbol.upper()
        ticker_error: Exception | None = None
        try:
            parsed = self._ticker_news(symbol)
        except Exception as exc:
            # Must not hide the search fallback: when Yahoo broke the ticker
            # news endpoint, yfinance raised on every call.
            logger.warning(
                "Ticker news for %s failed: %s",
                symbol,
                exc,
                exc_info=logger.isEnabledFor(logging.DEBUG),
            )
            parsed, ticker_error = [], exc
        # Decide on the fallback after the age cutoff: ticker news holding
        # only stale articles would otherwise hide fresh search results.
        items = self._recent_unique(parsed, symbol)
        if not items:
            try:
                parsed = self._search_news(symbol)
            except Exception as exc:
                logger.warning(
                    "News search for %s failed: %s",
                    symbol,
                    exc,
                    exc_info=logger.isEnabledFor(logging.DEBUG),
                )
                if ticker_error is not None:
                    # Both requests failed: report it instead of "no news".
                    raise ticker_error from None
                parsed = []
            items = self._recent_unique(parsed, symbol)
        items.sort(key=lambda x: x.timestamp, reverse=True)
        return items[:limit]

    def _recent_unique(
        self, parsed: list["NewsItem | None"], symbol: str
    ) -> list["NewsItem"]:
        """Drop unparseable, stale and duplicate items; tag the rest with *symbol*."""
        seen_keys: set[str] = set()
        items: list[NewsItem] = []
        for item in parsed:
            if item is None or not self._is_recent(item):
                continue
            key = item.url or f"{item.timestamp}:{item.headline}"
            if key in seen_keys:
                continue
            seen_keys.add(key)
            item.symbol = symbol
            items.append(item)
        return items

    def fetch_for_symbols(
        self, symbols: list[str], max_items: int = 10
    ) -> list["NewsItem"]:
        """Fetch, deduplicate, and sort news across all symbols.

        Returns the *max_items* most recent unique articles sorted by
        timestamp descending.
        """
        unique_symbols = sorted({s.upper() for s in symbols})
        seen_keys: set[str] = set()
        all_items: list[NewsItem] = []

        futures = {
            _EXECUTOR.submit(self.fetch, sym, max_items): sym for sym in unique_symbols
        }
        for future in as_completed(futures):
            for item in future.result():
                key = item.url or f"{item.timestamp}:{item.headline}"
                if key not in seen_keys:
                    seen_keys.add(key)
                    all_items.append(item)

        all_items.sort(key=lambda x: x.timestamp, reverse=True)
        return all_items[:max_items]
