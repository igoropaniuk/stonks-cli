"""Unit tests for NewsFetcher."""

import logging
from datetime import datetime
from unittest.mock import PropertyMock, patch

import pytest

from stonks_cli.news_fetcher import NewsFetcher, NewsItem
from stonks_cli.yf_session import yf_session

# Fixed "now" used across TestFetch so fixture dates (2026-03-31) are always
# within the recency window regardless of when the tests are run.
_FIXED_NOW = datetime.fromisoformat("2026-04-01T12:00:00+00:00")

_AAPL_ITEMS = [
    NewsItem("Apple hits high", "Reuters", "Mar 31 09:00", "https://r.com/1", 1000),
    NewsItem("Apple Q1 results", "Bloomberg", "Mar 30 14:00", "https://b.com/2", 900),
]
_NVDA_ITEMS = [
    NewsItem("Nvidia beats estimates", "CNBC", "Mar 31 10:00", "https://c.com/3", 1100),
    # duplicate URL -- should be deduplicated
    NewsItem("Apple hits high", "Reuters", "Mar 31 09:00", "https://r.com/1", 1000),
]

_RAW_ARTICLE = {
    "content": {
        "title": "Apple hits all-time high",
        "pubDate": "2026-03-31T09:00:00Z",
        "provider": {"displayName": "Reuters"},
        "canonicalUrl": {"url": "https://reuters.com/1"},
    }
}


# 2026-03-31T09:00:00Z, the shape ``yf.Search().news`` returns.
_SEARCH_ARTICLE = {
    "title": "Apple unveils new chip",
    "publisher": "The Wall Street Journal",
    "link": "https://finance.yahoo.com/a/1",
    "providerPublishTime": 1774947600,
    "type": "STORY",
    "relatedTickers": ["AAPL", "TSM"],
}


def _make_fetcher(symbol_map: dict) -> NewsFetcher:
    fetcher = NewsFetcher()
    fetcher.fetch = lambda sym, limit=None: symbol_map.get(sym.upper(), [])  # type: ignore[method-assign]
    return fetcher


class TestParseItem:
    def test_parses_headline(self):
        item = NewsFetcher._parse_item(_RAW_ARTICLE)
        assert item is not None
        assert item.headline == "Apple hits all-time high"

    def test_parses_source(self):
        item = NewsFetcher._parse_item(_RAW_ARTICLE)
        assert item is not None
        assert item.source == "Reuters"

    def test_parses_url(self):
        item = NewsFetcher._parse_item(_RAW_ARTICLE)
        assert item is not None
        assert item.url == "https://reuters.com/1"

    def test_parses_timestamp(self):
        item = NewsFetcher._parse_item(_RAW_ARTICLE)
        assert item is not None
        assert item.timestamp > 0

    def test_parses_published_at_format(self):
        item = NewsFetcher._parse_item(_RAW_ARTICLE)
        assert item is not None
        # Should not be the fallback "N/A"
        assert item.published_at != "N/A"

    def test_returns_none_for_missing_title(self):
        assert NewsFetcher._parse_item({"content": {}}) is None

    def test_returns_none_for_missing_content(self):
        assert NewsFetcher._parse_item({}) is None

    def test_returns_none_for_non_dict_content(self):
        assert NewsFetcher._parse_item({"content": "not a dict"}) is None

    def test_returns_none_for_empty_title(self):
        raw = {"content": {"title": "   "}}
        assert NewsFetcher._parse_item(raw) is None

    def test_falls_back_to_click_through_url(self):
        raw = {
            "content": {
                "title": "Test",
                "pubDate": "2026-03-31T09:00:00Z",
                "provider": {"displayName": "X"},
                "clickThroughUrl": {"url": "https://click.com/1"},
            }
        }
        item = NewsFetcher._parse_item(raw)
        assert item is not None
        assert item.url == "https://click.com/1"

    def test_handles_missing_pub_date(self):
        raw = {
            "content": {
                "title": "No date article",
                "provider": {"displayName": "Reuters"},
                "canonicalUrl": {"url": "https://reuters.com/1"},
            }
        }
        item = NewsFetcher._parse_item(raw)
        assert item is not None
        assert item.published_at == "N/A"
        assert item.timestamp == 0

    def test_handles_invalid_pub_date(self):
        raw = {
            "content": {
                "title": "Bad date",
                "pubDate": "not-a-date",
                "provider": {"displayName": "Reuters"},
                "canonicalUrl": {"url": "https://reuters.com/1"},
            }
        }
        item = NewsFetcher._parse_item(raw)
        assert item is not None
        assert item.published_at == "N/A"
        assert item.timestamp == 0

    def test_handles_missing_provider(self):
        raw = {
            "content": {
                "title": "No source",
                "pubDate": "2026-03-31T09:00:00Z",
                "canonicalUrl": {"url": "https://reuters.com/1"},
            }
        }
        item = NewsFetcher._parse_item(raw)
        assert item is not None
        assert item.source == ""

    def test_handles_none_canonical_url(self):
        raw = {
            "content": {
                "title": "No URL",
                "pubDate": "2026-03-31T09:00:00Z",
                "provider": {"displayName": "Reuters"},
                "canonicalUrl": None,
                "clickThroughUrl": None,
            }
        }
        item = NewsFetcher._parse_item(raw)
        assert item is not None
        assert item.url == ""


class TestFetch:
    @pytest.fixture(autouse=True)
    def _pin_now(self):
        """Pin datetime.now to _FIXED_NOW so fixture dates are always recent."""
        with patch("stonks_cli.news_fetcher.datetime") as mock_dt:
            mock_dt.now.return_value = _FIXED_NOW
            mock_dt.fromisoformat.side_effect = datetime.fromisoformat
            mock_dt.fromtimestamp.side_effect = datetime.fromtimestamp
            yield

    @pytest.fixture(autouse=True)
    def search(self):
        """Keep the search fallback off the network; empty unless a test fills it."""
        with patch("yfinance.Search") as mock_search_cls:
            mock_search_cls.return_value.news = []
            yield mock_search_cls

    def test_calls_yfinance(self):
        with patch("yfinance.Ticker") as mock_ticker_cls:
            mock_ticker_cls.return_value.news = [_RAW_ARTICLE]
            fetcher = NewsFetcher()
            items = fetcher.fetch("AAPL")
        mock_ticker_cls.assert_called_once_with("AAPL", session=yf_session())
        assert len(items) == 1

    def test_handles_empty_news(self):
        with patch("yfinance.Ticker") as mock_ticker_cls:
            mock_ticker_cls.return_value.news = []
            fetcher = NewsFetcher()
            items = fetcher.fetch("AAPL")
        assert items == []

    def test_handles_none_news(self):
        with patch("yfinance.Ticker") as mock_ticker_cls:
            mock_ticker_cls.return_value.news = None
            fetcher = NewsFetcher()
            items = fetcher.fetch("AAPL")
        assert items == []

    def test_skips_unparseable_items(self):
        with patch("yfinance.Ticker") as mock_ticker_cls:
            mock_ticker_cls.return_value.news = [{"content": {}}, _RAW_ARTICLE]
            fetcher = NewsFetcher()
            items = fetcher.fetch("AAPL")
        assert len(items) == 1
        assert items[0].headline == "Apple hits all-time high"

    def test_uppercases_symbol(self):
        with patch("yfinance.Ticker") as mock_ticker_cls:
            mock_ticker_cls.return_value.news = []
            fetcher = NewsFetcher()
            fetcher.fetch("aapl")
        mock_ticker_cls.assert_called_once_with("AAPL", session=yf_session())

    def test_sorted_by_timestamp_descending(self):
        older = {
            "content": {
                "title": "Older article",
                "pubDate": "2026-03-30T09:00:00Z",
                "provider": {"displayName": "Reuters"},
                "canonicalUrl": {"url": "https://reuters.com/old"},
            }
        }
        with patch("yfinance.Ticker") as mock_ticker_cls:
            mock_ticker_cls.return_value.news = [older, _RAW_ARTICLE]
            items = NewsFetcher().fetch("AAPL")
        assert items[0].headline == "Apple hits all-time high"
        assert items[1].headline == "Older article"

    def test_respects_default_limit(self):
        many = [
            {
                "content": {
                    "title": f"Article {i}",
                    "pubDate": "2026-03-31T09:00:00Z",
                    "provider": {"displayName": "Reuters"},
                    "canonicalUrl": {"url": f"https://reuters.com/{i}"},
                }
            }
            for i in range(15)
        ]
        with patch("yfinance.Ticker") as mock_ticker_cls:
            mock_ticker_cls.return_value.news = many
            items = NewsFetcher().fetch("AAPL")
        assert len(items) <= NewsFetcher._MAX_ITEMS

    def test_custom_limit(self):
        many = [
            {
                "content": {
                    "title": f"Article {i}",
                    "pubDate": "2026-03-31T09:00:00Z",
                    "provider": {"displayName": "Reuters"},
                    "canonicalUrl": {"url": f"https://reuters.com/{i}"},
                }
            }
            for i in range(15)
        ]
        with patch("yfinance.Ticker") as mock_ticker_cls:
            mock_ticker_cls.return_value.news = many
            items = NewsFetcher().fetch("AAPL", limit=3)
        assert len(items) == 3

    def test_parses_all_items_before_slicing(self):
        """Invalid items should not consume the limit budget."""
        invalid = {"content": {}}
        valid = _RAW_ARTICLE
        with patch("yfinance.Ticker") as mock_ticker_cls:
            # 4 invalid + 1 valid; with limit=1 we should still get 1
            mock_ticker_cls.return_value.news = [
                invalid,
                invalid,
                invalid,
                invalid,
                valid,
            ]
            items = NewsFetcher().fetch("AAPL", limit=1)
        assert len(items) == 1
        assert items[0].headline == "Apple hits all-time high"

    def test_deduplicates_by_url(self):
        duplicate = dict(_RAW_ARTICLE)
        with patch("yfinance.Ticker") as mock_ticker_cls:
            mock_ticker_cls.return_value.news = [_RAW_ARTICLE, duplicate]
            items = NewsFetcher().fetch("AAPL")
        assert len(items) == 1

    def test_deduplicates_no_url_by_timestamp_and_headline(self):
        no_url = {
            "content": {
                "title": "No URL article",
                "pubDate": "2026-03-31T09:00:00Z",
                "provider": {"displayName": "Reuters"},
            }
        }
        with patch("yfinance.Ticker") as mock_ticker_cls:
            mock_ticker_cls.return_value.news = [no_url, no_url]
            items = NewsFetcher().fetch("AAPL")
        assert len(items) == 1

    def test_zero_limit_returns_empty(self):
        with patch("yfinance.Ticker") as mock_ticker_cls:
            mock_ticker_cls.return_value.news = [_RAW_ARTICLE]
            items = NewsFetcher().fetch("AAPL", limit=0)
        assert items == []

    @patch("stonks_cli.news_fetcher.datetime")
    def test_filters_out_stale_articles(self, mock_datetime):
        mock_datetime.now.return_value = datetime.fromisoformat(
            "2026-03-31T12:00:00+00:00"
        )
        mock_datetime.fromisoformat.side_effect = datetime.fromisoformat
        with patch("yfinance.Ticker") as mock_ticker_cls:
            mock_ticker_cls.return_value.news = [
                _RAW_ARTICLE,
                {
                    "content": {
                        "title": "Very old article",
                        "pubDate": "2025-04-04T09:00:00Z",
                        "provider": {"displayName": "Reuters"},
                        "canonicalUrl": {"url": "https://reuters.com/old"},
                    }
                },
            ]
            fetcher = NewsFetcher()
            items = fetcher.fetch("AAPL")
        assert [item.headline for item in items] == ["Apple hits all-time high"]

    def test_searches_when_ticker_news_is_empty(self, search):
        search.return_value.news = [_SEARCH_ARTICLE]
        with patch("yfinance.Ticker") as mock_ticker_cls:
            mock_ticker_cls.return_value.news = []
            items = NewsFetcher().fetch("aapl")
        assert search.call_args.args == ("AAPL",)
        assert search.call_args.kwargs["session"] is yf_session()
        assert [
            (i.headline, i.source, i.url, i.timestamp, i.symbol) for i in items
        ] == [
            (
                "Apple unveils new chip",
                "The Wall Street Journal",
                "https://finance.yahoo.com/a/1",
                1774947600,
                "AAPL",
            )
        ]

    def test_search_keeps_only_articles_tagged_with_the_symbol(self, search):
        untagged = {
            **_SEARCH_ARTICLE,
            "link": "https://x/2",
            "relatedTickers": ["MSFT"],
        }
        no_tags = {**_SEARCH_ARTICLE, "link": "https://x/3"}
        del no_tags["relatedTickers"]
        search.return_value.news = [_SEARCH_ARTICLE, untagged, no_tags]
        with patch("yfinance.Ticker") as mock_ticker_cls:
            mock_ticker_cls.return_value.news = None
            items = NewsFetcher().fetch("AAPL")
        assert [i.url for i in items] == ["https://finance.yahoo.com/a/1"]

    def test_searches_when_ticker_news_fails(self, search, caplog):
        """Yahoo's ticker news endpoint started answering with an error
        page and yfinance raised "YAHOO! FINANCE IS CURRENTLY DOWN" on
        every call; that exception skipped the search fallback and emptied
        the whole feed."""
        search.return_value.news = [_SEARCH_ARTICLE]
        with patch("yfinance.Ticker") as mock_ticker_cls:
            type(mock_ticker_cls.return_value).news = PropertyMock(
                side_effect=RuntimeError("*** YAHOO! FINANCE IS CURRENTLY DOWN! ***")
            )
            with caplog.at_level(logging.WARNING, logger="stonks_cli.news_fetcher"):
                items = NewsFetcher().fetch("AAPL")
        assert [i.headline for i in items] == ["Apple unveils new chip"]
        assert "Ticker news for AAPL failed" in caplog.text

    def test_raises_when_ticker_news_and_search_both_fail(self, search, caplog):
        """With both requests failing, ``stonks feed`` must report the error
        instead of printing "No recent news" and exiting 0."""
        search.side_effect = RuntimeError("search down")
        with patch("yfinance.Ticker") as mock_ticker_cls:
            type(mock_ticker_cls.return_value).news = PropertyMock(
                side_effect=RuntimeError("*** YAHOO! FINANCE IS CURRENTLY DOWN! ***")
            )
            with (
                caplog.at_level(logging.WARNING, logger="stonks_cli.news_fetcher"),
                pytest.raises(RuntimeError, match="CURRENTLY DOWN"),
            ):
                NewsFetcher().fetch("AAPL")
        assert "News search for AAPL failed" in caplog.text

    def test_searches_when_ticker_news_is_all_stale(self, search):
        """Ticker news with only articles past the age cutoff used to skip
        the search fallback and leave the feed empty."""
        stale = {
            "content": {
                **_RAW_ARTICLE["content"],
                "pubDate": "2026-03-01T09:00:00Z",
            }
        }
        search.return_value.news = [_SEARCH_ARTICLE]
        with patch("yfinance.Ticker") as mock_ticker_cls:
            mock_ticker_cls.return_value.news = [stale]
            items = NewsFetcher().fetch("AAPL")
        assert [i.headline for i in items] == ["Apple unveils new chip"]

    def test_no_search_when_ticker_news_has_articles(self, search):
        with patch("yfinance.Ticker") as mock_ticker_cls:
            mock_ticker_cls.return_value.news = [_RAW_ARTICLE]
            items = NewsFetcher().fetch("AAPL")
        search.assert_not_called()
        assert len(items) == 1

    def test_search_failure_returns_empty_and_logs(self, search, caplog):
        search.side_effect = RuntimeError("Yahoo is down")
        with patch("yfinance.Ticker") as mock_ticker_cls:
            mock_ticker_cls.return_value.news = []
            with caplog.at_level(logging.WARNING, logger="stonks_cli.news_fetcher"):
                items = NewsFetcher().fetch("AAPL")
        assert items == []
        assert "News search for AAPL failed" in caplog.text

    @pytest.mark.parametrize(
        ("level", "traceback"), [(logging.WARNING, False), (logging.DEBUG, True)]
    )
    def test_failures_log_one_line_unless_debugging(
        self, search, caplog, level, traceback
    ):
        """A flaky connection logged a 30-line traceback per symbol per
        refresh; the reason alone is enough outside DEBUG."""
        search.side_effect = RuntimeError("search down")
        with patch("yfinance.Ticker") as mock_ticker_cls:
            type(mock_ticker_cls.return_value).news = PropertyMock(
                side_effect=RuntimeError("ticker down")
            )
            with (
                caplog.at_level(level, logger="stonks_cli.news_fetcher"),
                pytest.raises(RuntimeError),
            ):
                NewsFetcher().fetch("AAPL")
        messages = [r.getMessage() for r in caplog.records]
        assert "Ticker news for AAPL failed: ticker down" in messages
        assert "News search for AAPL failed: search down" in messages
        assert all(bool(r.exc_info) is traceback for r in caplog.records)


class TestParseSearchItem:
    def test_parses_fields(self):
        item = NewsFetcher._parse_search_item(_SEARCH_ARTICLE)
        assert item is not None
        assert item.headline == "Apple unveils new chip"
        assert item.source == "The Wall Street Journal"
        assert item.url == "https://finance.yahoo.com/a/1"
        assert item.timestamp == 1774947600
        assert item.published_at != "N/A"

    @pytest.mark.parametrize("title", [None, "", "   "])
    def test_returns_none_without_title(self, title):
        assert NewsFetcher._parse_search_item({"title": title}) is None

    @pytest.mark.parametrize("ts", [None, 0, "1774947600"])
    def test_missing_or_bad_time(self, ts):
        item = NewsFetcher._parse_search_item({"title": "x", "providerPublishTime": ts})
        assert item is not None
        assert (item.timestamp, item.published_at) == (0, "N/A")


class TestFetchForSymbols:
    def test_returns_merged_items(self):
        fetcher = _make_fetcher({"AAPL": _AAPL_ITEMS, "NVDA": _NVDA_ITEMS})
        items = fetcher.fetch_for_symbols(["AAPL", "NVDA"])
        headlines = [i.headline for i in items]
        assert "Apple hits high" in headlines
        assert "Nvidia beats estimates" in headlines

    def test_deduplicates_by_url(self):
        fetcher = _make_fetcher({"AAPL": _AAPL_ITEMS, "NVDA": _NVDA_ITEMS})
        items = fetcher.fetch_for_symbols(["AAPL", "NVDA"])
        urls = [i.url for i in items]
        assert len(urls) == len(set(urls))

    def test_sorted_by_timestamp_descending(self):
        fetcher = _make_fetcher({"AAPL": _AAPL_ITEMS, "NVDA": _NVDA_ITEMS})
        items = fetcher.fetch_for_symbols(["AAPL", "NVDA"])
        timestamps = [i.timestamp for i in items]
        assert timestamps == sorted(timestamps, reverse=True)

    def test_respects_max_items(self):
        fetcher = _make_fetcher({"AAPL": _AAPL_ITEMS, "NVDA": _NVDA_ITEMS})
        items = fetcher.fetch_for_symbols(["AAPL", "NVDA"], max_items=2)
        assert len(items) <= 2

    def test_fetches_all_symbols(self):
        import threading

        calls: list[str] = []
        lock = threading.Lock()
        fetcher = _make_fetcher({})

        def _fetch(sym, limit=None):  # type: ignore[misc]
            with lock:
                calls.append(sym)
            return []

        fetcher.fetch = _fetch  # type: ignore[method-assign]
        fetcher.fetch_for_symbols(["A", "B", "C", "D", "E", "F"])
        assert set(calls) == {"A", "B", "C", "D", "E", "F"}

    def test_reuses_worker_threads_across_calls(self):
        """Under yfinance every new thread opens its own curl handle and
        SQLite connection, which are only closed when the garbage collector
        runs.  A pool per call ran a TUI left open for days out of file
        descriptors, so calls must share a fixed set of threads."""
        import threading

        symbols = ["A", "B", "C", "D", "E", "F"]
        # Hold each call's fetches until all six run at once, so every
        # call needs six threads.
        barrier = threading.Barrier(len(symbols), timeout=5)
        threads: list[threading.Thread] = []
        lock = threading.Lock()
        fetcher = _make_fetcher({})

        def _fetch(sym, limit=None):  # type: ignore[misc]
            with lock:
                threads.append(threading.current_thread())
            barrier.wait()
            return []

        fetcher.fetch = _fetch  # type: ignore[method-assign]
        for _ in range(5):
            fetcher.fetch_for_symbols(symbols)
        assert len(threads) == 30
        assert len(set(threads)) <= 10

    def test_empty_symbols_returns_empty(self):
        fetcher = _make_fetcher({})
        assert fetcher.fetch_for_symbols([]) == []

    def test_includes_items_without_url(self):
        no_url = NewsItem("No URL article", "Reuters", "Mar 31 09:00", "", 500)
        fetcher = _make_fetcher({"AAPL": [no_url, *_AAPL_ITEMS]})
        items = fetcher.fetch_for_symbols(["AAPL"])
        assert any(i.headline == "No URL article" for i in items)

    def test_deduplicates_items_without_url(self):
        no_url = NewsItem("No URL article", "Reuters", "Mar 31 09:00", "", 500)
        fetcher = _make_fetcher({"AAPL": [no_url, no_url]})
        items = fetcher.fetch_for_symbols(["AAPL"])
        assert len(items) == 1
