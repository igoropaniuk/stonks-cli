"""Tests for stonks_cli.forex."""

import pandas as pd
import pytest

from stonks_cli import forex


def _close(**cols: list[float]) -> pd.DataFrame:
    return pd.DataFrame({k.replace("_", "="): v for k, v in cols.items()})


class TestPairSymbols:
    def test_usd_base_needs_no_cross(self):
        assert forex.pair_symbols(["EUR", "USD"], "USD") == ["EURUSD=X", "USDEUR=X"]

    def test_non_usd_base_adds_usd_crosses(self):
        assert forex.pair_symbols(["UAH"], "EUR") == [
            "UAHEUR=X",
            "EURUAH=X",
            "UAHUSD=X",
            "USDUAH=X",
            "USDEUR=X",
            "EURUSD=X",
        ]


class TestRateSeries:
    def test_direct_then_inverse(self):
        assert forex.rate_series(_close(EURUSD_X=[1.1]), "EUR", "USD").iloc[0] == 1.1
        inverse = forex.rate_series(_close(USDEUR_X=[0.5]), "EUR", "USD")
        assert inverse.iloc[0] == pytest.approx(2.0)

    def test_cross_through_usd(self):
        close = _close(UAHUSD_X=[0.025], EURUSD_X=[1.25])
        assert forex.rate_series(close, "UAH", "EUR").iloc[0] == pytest.approx(0.02)
        assert forex.is_cross(close, "UAH", "EUR")

    @pytest.mark.parametrize("bad", [0.0, -1.0, float("nan"), float("inf")])
    def test_unusable_values_are_missing(self, bad):
        assert forex.rate_series(_close(EURUSD_X=[bad]), "EUR", "USD") is None

    def test_latest_rate_skips_trailing_gap(self):
        series = forex.rate_series(_close(EURUSD_X=[1.1, float("nan")]), "EUR", "USD")
        assert forex.latest_rate(series) == pytest.approx(1.1)


class TestSpotRate:
    def test_direct_inverse_and_missing(self):
        assert forex.spot_rate(_close(EURUSD_X=[1.1, 1.2]), "EUR", "USD") == 1.2
        assert forex.spot_rate(_close(USDEUR_X=[0.5]), "EUR", "USD") == 2.0
        assert forex.spot_rate(_close(USDEUR_X=[0.5]), "GBP", "USD") is None

    def test_cross_legs_last_priced_on_different_days(self):
        """Regression: a row-by-row cross of legs dated a day apart had no
        value, so UAH holdings showed N/A in an EUR portfolio."""
        nan = float("nan")
        close = _close(UAHUSD_X=[0.025, nan], USDEUR_X=[nan, 0.8])
        assert forex.rate_series(close, "UAH", "EUR") is None
        assert forex.spot_rate(close, "UAH", "EUR") == pytest.approx(0.02)
