"""Unit tests for show_news.format_news."""

from datetime import datetime

from stonks_cli.news_fetcher import NewsItem
from stonks_cli.show_news import format_news

_ITEMS = [
    NewsItem(
        headline="Apple hits all-time high",
        source="Reuters",
        timestamp=int(datetime(2026, 3, 31, 9, 0).timestamp()),
        url="https://reuters.com/1",
        symbol="AAPL",
    ),
    NewsItem(
        headline="iPhone sales beat estimates",
        source="Bloomberg",
        timestamp=int(datetime(2026, 3, 30, 14, 30).timestamp()),
        url="https://bloomberg.com/2",
        symbol="AAPL",
    ),
]


class TestFormatNews:
    def test_header_contains_symbol(self):
        out = format_news("aapl", _ITEMS)
        assert "AAPL" in out

    def test_empty_items_returns_no_news_message(self):
        out = format_news("AAPL", [])
        assert "No recent news" in out
        assert "AAPL" in out

    def test_multiple_items_shown(self):
        out = format_news("AAPL", _ITEMS)
        assert "Apple hits all-time high" in out
        assert "iPhone sales beat estimates" in out

    def test_headlines_shown(self):
        out = format_news("AAPL", _ITEMS)
        assert "Apple hits all-time high" in out
        assert "iPhone sales beat estimates" in out

    def test_source_shown(self):
        out = format_news("AAPL", _ITEMS)
        assert "Reuters" in out
        assert "Bloomberg" in out

    def test_published_at_shown(self):
        out = format_news("AAPL", _ITEMS)
        assert "Mar 31 09:00" in out

    def test_url_shown(self):
        out = format_news("AAPL", _ITEMS)
        assert "https://reuters.com/1" in out
        assert "https://bloomberg.com/2" in out
