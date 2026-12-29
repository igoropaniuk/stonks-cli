"""CLI formatted output for the ``feed`` command."""

from stonks_cli.formatting import fmt_news_time
from stonks_cli.news_fetcher import NewsItem


def format_news(symbol: str, items: list[NewsItem]) -> str:
    """Build a plain-text news feed for *symbol*."""
    if not items:
        return f"No recent news found for {symbol.upper()}."

    header = f"Latest news: {symbol.upper()}"
    lines = [header, "=" * len(header)]
    for item in items:
        lines.append(f"\n{item.headline}")
        lines.append(f"   {item.source}  --  {fmt_news_time(item.timestamp)}")
        lines.append(f"   {item.url}")
    return "\n".join(lines)
