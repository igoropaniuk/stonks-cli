"""Tests for the JSON views in stonks_cli.serialize."""

import dataclasses
import json
from datetime import date

import pytest

from stonks_cli.bonds import BondInfo
from stonks_cli.market import MarketSnapshot
from stonks_cli.market_session import Session
from stonks_cli.models import CashPosition, Portfolio, Position, WatchlistItem
from stonks_cli.news_fetcher import NewsItem
from stonks_cli.serialize import (
    detail_data,
    news_data,
    portfolio_data,
    show_data,
    to_json,
)
from tests.helpers import snapshot_from_maps
from tests.test_show_detail import _EMPTY, _MINIMAL

PORTFOLIO = Portfolio(
    name="main",
    positions=[Position("AAPL", 10, 150.0), Position("SAP.DE", 2, 100.0, "EUR")],
    watchlist=[WatchlistItem("TSLA")],
    cash=[CashPosition("EUR", 1000.0)],
)
SNAP = snapshot_from_maps(
    prices={"AAPL": 160.0, "SAP.DE": 120.0, "TSLA": 240.0},
    prev_closes={"AAPL": 150.0, "TSLA": 250.0},
    sessions={"TSLA": Session.POST},
    exchange_codes={"AAPL": "NMS"},
    forex_rates={"USD": {"USD": 1.0, "EUR": 1.1}},
)


def _rows() -> dict[str, dict]:
    rows = portfolio_data(PORTFOLIO, SNAP)["rows"]
    return {r.get("symbol") or r["currency"] + " cash": r for r in rows}


class TestPortfolioData:
    def test_position_row_has_raw_values(self):
        assert _rows()["AAPL"] == {
            "kind": "position",
            "symbol": "AAPL",
            "exchange": "NASDAQ",
            "currency": "USD",
            "price_unit": "currency",
            "face_value": None,
            "quantity": 10,
            "avg_cost": 150.0,
            "last_price": 160.0,
            "session": "regular",
            "daily_change": 10.0,
            "daily_change_pct": pytest.approx(6.6667, rel=1e-4),
            "market_value": 1600.0,
            "market_value_base": 1600.0,
            "unrealized_pnl": 100.0,
            "unrealized_pnl_pct": pytest.approx(100.0 / 1500.0 * 100),
            # Total: 1600 + 240 * 1.1 + 1000 * 1.1 = 2964
            "weight_pct": pytest.approx(1600.0 / 2964.0 * 100),
        }

    def test_position_values_are_in_its_currency(self):
        sap = _rows()["SAP.DE"]
        assert sap["currency"] == "EUR"
        assert sap["market_value"] == 240.0
        assert sap["market_value_base"] == pytest.approx(264.0)
        # No previous close: unknown, not zero.
        assert sap["daily_change"] is None

    def test_bond_prices_are_in_percent_of_par(self):
        bond = BondInfo(maturity=date(2031, 9, 30), coupon=5.0, face_value=1000.0)
        portfolio = Portfolio(positions=[Position("US-T", 2, 98.0, bond=bond)])
        snap = snapshot_from_maps(
            prices={"US-T": 99.0}, forex_rates={"USD": {"USD": 1.0}}
        )
        (row,) = portfolio_data(portfolio, snap)["rows"]
        assert row["price_unit"] == "percent_of_par"
        assert row["face_value"] == 1000.0
        assert row["avg_cost"] == 98.0
        assert row["last_price"] == 99.0
        assert row["unrealized_pnl"] == pytest.approx(2 * 1000.0 * 1.0 / 100)

    def test_integer_quantity_stays_exact(self):
        qty = 2**53 + 1
        portfolio = Portfolio(positions=[Position("AAPL", qty, 1.0)])
        (row,) = portfolio_data(portfolio, MarketSnapshot())["rows"]
        assert json.loads(to_json(row))["quantity"] == qty

    def test_watchlist_row_has_no_holding_fields(self):
        assert _rows()["TSLA"] == {
            "kind": "watchlist",
            "symbol": "TSLA",
            "exchange": "NYSE/NASDAQ",
            "last_price": 240.0,
            "session": "post",
            "daily_change": -10.0,
            "daily_change_pct": -4.0,
        }

    def test_cash_row_is_valued_in_base_currency(self):
        assert _rows()["EUR cash"] == {
            "kind": "cash",
            "currency": "EUR",
            "amount": 1000.0,
            "rate": 1.1,
            "market_value": pytest.approx(1100.0),
            "weight_pct": pytest.approx(1100.0 / 2964.0 * 100),
        }

    def test_totals_in_base_currency(self):
        data = portfolio_data(PORTFOLIO, SNAP)
        assert data["name"] == "main"
        assert data["base_currency"] == "USD"
        assert data["totals"] == {
            "cost": pytest.approx(1500.0 + 200.0 * 1.1 + 1100.0),
            "market_value": pytest.approx(1600.0 + 240.0 * 1.1 + 1100.0),
            "daily_change": 100.0,
            "daily_change_pct": pytest.approx(100.0 / (2964.0 - 100.0) * 100),
            "unrealized_pnl": pytest.approx(100.0 + 40.0 * 1.1),
            "unrealized_pnl_pct": pytest.approx(144.0 / 1720.0 * 100),
        }

    def test_missing_price_is_null(self):
        data = portfolio_data(PORTFOLIO, MarketSnapshot())
        aapl = next(r for r in data["rows"] if r.get("symbol") == "AAPL")
        assert aapl["last_price"] is None
        assert aapl["market_value"] is None
        assert data["totals"]["market_value"] is None

    def test_non_finite_values_are_null(self):
        snap = snapshot_from_maps(
            prices={"AAPL": float("nan")}, forex_rates={"USD": {"USD": 1.0}}
        )
        aapl = portfolio_data(Portfolio(positions=[Position("AAPL", 1, 1.0)]), snap)
        assert aapl["rows"][0]["last_price"] is None
        to_json(aapl)  # must not raise


class TestDetailData:
    def test_minimal_detail(self):
        data = detail_data(_MINIMAL)
        assert data["symbol"] == "AAPL"
        assert data["name"] == "Apple Inc."
        assert data["summary"]["previousClose"] == 150.0
        assert data["performance"]["YTD Return"] == {"stock": 8.14, "sp500": -3.08}
        assert data["earnings"][0] == {
            "quarter": "Q1 FY25",
            "eps_actual": 1.5,
            "eps_estimate": 1.45,
            "eps_difference": 0.05,
        }
        assert data["next_eps_estimate"] == 1.7
        assert data["revenue"][1] == {
            "quarter": "Q2 FY25",
            "revenue_billions": 95.0,
            "net_income_billions": 27.0,
        }
        assert data["analyst"] == {
            "recommendation": "buy",
            "analysts": 36,
            "price_targets": {"low": 140.0, "mean": 180.0, "high": 220.0},
            "recommendations": [],
        }
        assert data["valuation"] == {"trailingPE": 32.5}
        assert data["financials"] == {"profitMargins": 0.255}
        assert "price_histories" not in data
        json.loads(to_json(data))

    def test_earnings_quarter_kept_when_a_value_list_is_short(self):
        detail = dataclasses.replace(_MINIMAL, eps_diff=[])
        earnings = detail_data(detail)["earnings"]
        assert len(earnings) == len(_MINIMAL.eps_quarters)
        assert earnings[0]["eps_actual"] == 1.5
        assert earnings[0]["eps_difference"] is None

    def test_unknown_values_are_null(self):
        data = detail_data(_EMPTY)
        assert data["analyst"]["recommendation"] is None
        assert data["next_eps_estimate"] is None
        assert data["earnings"] == []
        assert data["summary"] == {}


class TestNewsData:
    def test_items_with_utc_time(self):
        item = NewsItem(
            "Apple ships", "Reuters", "Dec 24 10:00", "https://x/1", 1766570400
        )
        assert news_data("aapl", [item]) == {
            "symbol": "AAPL",
            "items": [
                {
                    "headline": "Apple ships",
                    "source": "Reuters",
                    "url": "https://x/1",
                    "published": "2025-12-24T10:00:00+00:00",
                }
            ],
        }

    def test_missing_time_is_null(self):
        item = NewsItem("Apple ships", "Reuters", "", "https://x/1")
        assert news_data("AAPL", [item])["items"][0]["published"] is None

    def test_no_news(self):
        assert news_data("AAPL", []) == {"symbol": "AAPL", "items": []}


class TestToJson:
    def test_show_document_round_trips(self):
        doc = show_data([PORTFOLIO, Portfolio(name="empty")], SNAP)
        decoded = json.loads(to_json(doc))
        assert [p["name"] for p in decoded["portfolios"]] == ["main", "empty"]
        assert decoded["portfolios"][1]["rows"] == []

    def test_rejects_nan(self):
        with pytest.raises(ValueError):
            to_json({"x": float("nan")})
