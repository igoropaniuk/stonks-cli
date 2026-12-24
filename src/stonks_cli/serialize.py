"""Plain-data views of portfolios, stock detail and news for JSON output.

Each function returns dicts, lists, strings, numbers and None only, so the
result can be passed to :func:`to_json` or any other encoder.  Values are
raw: numbers are not rounded or formatted, and a value the text output
shows as ``N/A`` or ``--`` is None.  Field names are part of the CLI's
interface; add fields rather than renaming them.
"""

import json
import math
from typing import Any

from stonks_cli.market import MarketSnapshot
from stonks_cli.market_session import Session
from stonks_cli.models import Portfolio, PortfolioTotals, portfolio_totals
from stonks_cli.portfolio_table import RowData, RowKind, build_row_data, total_chg_pct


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
            "unrealized_pnl": _num(rd.pnl),
        }
    return row


def _totals(totals: PortfolioTotals) -> dict[str, Any]:
    return {
        "cost": _num(totals.cost),
        "market_value": _num(totals.mkt_value),
        "daily_change": _num(totals.daily_chg),
        "daily_change_pct": _num(total_chg_pct(totals)),
        "unrealized_pnl": _num(totals.pnl),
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


def to_json(data: Any) -> str:
    """Encode *data* as indented JSON; NaN and infinity are rejected."""
    return json.dumps(data, indent=2, allow_nan=False)
