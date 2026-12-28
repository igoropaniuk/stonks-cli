"""Plain-data views of portfolios, stock detail and news for JSON output.

Each function returns dicts, lists, strings, numbers and None only, so the
result can be passed to :func:`to_json` or any other encoder.  Values are
raw: numbers are not rounded or formatted, and a value the text output
shows as ``N/A`` or ``--`` is None.  Field names are part of the CLI's
interface; add fields rather than renaming them.
"""

import json
import math
from datetime import UTC, datetime
from itertools import zip_longest
from typing import Any

from stonks_cli.market import MarketSnapshot
from stonks_cli.market_session import Session
from stonks_cli.models import Portfolio, PortfolioTotals, portfolio_totals
from stonks_cli.news_fetcher import NewsItem
from stonks_cli.portfolio_table import (
    RowData,
    RowKind,
    build_row_data,
    total_chg_pct,
    total_pnl_pct,
)
from stonks_cli.stock_detail import StockDetail


def _num(value: float | None) -> float | None:
    """Return *value* as a number, or None when it is missing or not finite.

    Integers stay integers: a float cannot hold every large quantity exactly.
    """
    if value is None or not math.isfinite(value):
        return None
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    return float(value)


def _session(session: str) -> str:
    # Session is a str Enum; str() of a member would give "Session.PRE".
    return session.value if isinstance(session, Session) else session


def _row(rd: RowData) -> dict[str, Any]:
    if rd.kind == RowKind.CASH:
        return {
            "kind": "cash",
            "currency": rd.symbol,
            "amount": _num(rd.qty),
            "rate": _num(rd.last),
            "market_value": _num(rd.mkt_value),
            "weight_pct": _num(rd.weight),
        }
    row: dict[str, Any] = {
        "kind": "position" if rd.kind == RowKind.POSITION else "watchlist",
        "symbol": rd.symbol,
        "exchange": rd.exchange,
    }
    if rd.kind == RowKind.POSITION:
        row |= {
            "currency": rd.currency,
            "price_unit": "currency" if rd.face_value is None else "percent_of_par",
            "face_value": _num(rd.face_value),
            "quantity": _num(rd.qty),
            "avg_cost": _num(rd.avg_cost),
        }
    row |= {
        "last_price": _num(rd.last),
        "session": _session(rd.session),
        "daily_change": _num(rd.chg_abs),
        "daily_change_pct": _num(rd.chg_pct),
    }
    if rd.kind == RowKind.POSITION:
        row |= {
            "market_value": _num(rd.mkt_value),
            "market_value_base": _num(rd.base_value),
            "unrealized_pnl": _num(rd.pnl),
            "unrealized_pnl_pct": _num(rd.pnl_pct),
            "weight_pct": _num(rd.weight),
        }
    return row


def _totals(totals: PortfolioTotals) -> dict[str, Any]:
    return {
        "cost": _num(totals.cost),
        "market_value": _num(totals.mkt_value),
        "daily_change": _num(totals.daily_chg),
        "daily_change_pct": _num(total_chg_pct(totals)),
        "unrealized_pnl": _num(totals.pnl),
        "unrealized_pnl_pct": _num(total_pnl_pct(totals)),
    }


def portfolio_data(portfolio: Portfolio, snap: MarketSnapshot) -> dict[str, Any]:
    """Return the rows and totals of *portfolio*, as ``stonks show`` prints them.

    Position values are in the position's currency; cash market values and
    all totals are in the portfolio's base currency.  A bond position's
    prices are in percent of par (``price_unit``), so its market value is
    not quantity times price.
    """
    totals = portfolio_totals(
        portfolio, snap.quotes, snap.rates(portfolio.base_currency)
    )
    return {
        "name": portfolio.name,
        "base_currency": portfolio.base_currency,
        "rows": [_row(rd) for rd in build_row_data(portfolio, snap)],
        "totals": _totals(totals),
    }


def show_data(portfolios: list[Portfolio], snap: MarketSnapshot) -> dict[str, Any]:
    """Return the ``stonks show --json`` document for *portfolios*."""
    return {"portfolios": [portfolio_data(p, snap) for p in portfolios]}


def _values(values: dict[str, float | None]) -> dict[str, float | None]:
    return {key: _num(value) for key, value in values.items()}


def detail_data(d: StockDetail) -> dict[str, Any]:
    """Return the ``stonks detail --json`` document for *d*.

    Summary, valuation and financials keep yfinance's ``Ticker.info`` key
    names; dates in them are Unix timestamps.  Returns are in percent and
    revenue figures in billions, as the text output shows them.  Price
    histories are left out.
    """
    return {
        "symbol": d.symbol,
        "name": d.name,
        "summary": _values(d.summary),
        "performance": {
            label: {"stock": _num(stock), "sp500": _num(sp500)}
            for label, (stock, sp500) in d.performance.items()
        },
        "earnings": [
            {
                "quarter": quarter,
                "eps_actual": _num(actual),
                "eps_estimate": _num(estimate),
                "eps_difference": _num(diff),
            }
            for quarter, actual, estimate, diff in zip_longest(
                d.eps_quarters, d.eps_actual, d.eps_estimate, d.eps_diff
            )
        ],
        "next_eps_estimate": _num(d.next_eps_estimate),
        "revenue": [
            {
                "quarter": quarter,
                "revenue_billions": _num(rev),
                "net_income_billions": _num(earn),
            }
            for quarter, rev, earn in zip_longest(
                d.rev_quarters, d.rev_values, d.earn_values
            )
        ],
        "analyst": {
            "recommendation": (
                None if d.recommendation_key == "N/A" else d.recommendation_key
            ),
            "analysts": d.num_analysts,
            "price_targets": _values(dict(d.price_targets)),
            "recommendations": d.recommendations,
        },
        "valuation": _values(d.valuation),
        "financials": _values(d.financials),
    }


def news_data(symbol: str, items: list[NewsItem]) -> dict[str, Any]:
    """Return the ``stonks feed --json`` document for *symbol*'s headlines.

    ``published`` is an ISO 8601 time in UTC, None when Yahoo gave no time.
    """
    return {
        "symbol": symbol.upper(),
        "items": [
            {
                "headline": item.headline,
                "source": item.source,
                "url": item.url,
                "published": (
                    datetime.fromtimestamp(item.timestamp, tz=UTC).isoformat()
                    if item.timestamp
                    else None
                ),
            }
            for item in items
        ],
    }


def to_json(data: Any) -> str:
    """Encode *data* as indented JSON; NaN and infinity are rejected."""
    return json.dumps(data, indent=2, allow_nan=False)
