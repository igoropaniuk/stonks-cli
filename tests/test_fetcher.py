"""Tests for stonks_cli.fetcher."""

import zoneinfo
from datetime import datetime
from datetime import time as dtime
from unittest.mock import MagicMock, PropertyMock, patch

import httpx
import pandas as pd
import pytest

from stonks_cli.crypto_fetcher import CryptoFetcher
from stonks_cli.exchanges import ExchangeSession, exchange_label
from stonks_cli.fetcher import PriceFetcher, QuoteInfo
from stonks_cli.yf_session import yf_session

_ET = zoneinfo.ZoneInfo("America/New_York")
_AMS = zoneinfo.ZoneInfo("Europe/Amsterdam")
_TYO = zoneinfo.ZoneInfo("Asia/Tokyo")

_PRE_MARKET_TS = datetime(2026, 3, 10, 7, 0, tzinfo=_ET)  # 07:00 ET  -- US pre
_REGULAR_TS = datetime(2026, 3, 10, 12, 0, tzinfo=_ET)  # 12:00 ET  -- US regular
_POST_MARKET_TS = datetime(2026, 3, 10, 17, 0, tzinfo=_ET)  # 17:00 ET  -- US post
_AMS_PRE_TS = datetime(
    2026, 3, 10, 8, 0, tzinfo=_AMS
)  # 08:00 CET -- before Euronext open
_AMS_REGULAR_TS = datetime(
    2026, 3, 10, 13, 0, tzinfo=_AMS
)  # 13:00 CET -- Euronext regular
_AMS_POST_TS = datetime(
    2026, 3, 10, 18, 0, tzinfo=_AMS
)  # 18:00 CET -- after Euronext close
_TYO_PRE_TS = datetime(2026, 3, 10, 8, 0, tzinfo=_TYO)  # 08:00 JST -- before TSE open
_TYO_REGULAR_TS = datetime(2026, 3, 10, 11, 0, tzinfo=_TYO)  # 11:00 JST -- TSE regular
_TYO_POST_TS = datetime(2026, 3, 10, 16, 0, tzinfo=_TYO)  # 16:00 JST -- after TSE close


def _close_df(prices: dict[str, float], date: str = "2026-03-10") -> pd.DataFrame:
    """Build a minimal yfinance-style DataFrame for the given symbol->price map.

    yfinance returns MultiIndex columns (field, ticker) so data["Close"]
    yields a DataFrame with ticker columns.
    """
    idx = pd.to_datetime([date])
    cols = pd.MultiIndex.from_product([["Close"], list(prices.keys())])
    data = [[v for v in prices.values()]]
    return pd.DataFrame(data, columns=cols, index=idx)


_FROZEN_NOW = pd.Timestamp("2026-03-21 10:00:00", tz="UTC")


def _extended_close_df(
    prices: dict[str, float], ts: datetime | None = None
) -> pd.DataFrame:
    """Like _close_df but with a timezone-aware timestamp for session detection."""
    if ts is None:
        ts = datetime(2026, 3, 21, 10, 0, tzinfo=zoneinfo.ZoneInfo("UTC"))
    idx = pd.DatetimeIndex([pd.Timestamp(ts)])
    cols = pd.MultiIndex.from_product([["Close"], list(prices.keys())])
    data = [[v for v in prices.values()]]
    return pd.DataFrame(data, columns=cols, index=idx)


@pytest.fixture
def fetcher() -> PriceFetcher:
    return PriceFetcher()


class TestFetchPrices:
    def test_empty_symbols_skips_download(self, fetcher: PriceFetcher):
        with patch("stonks_cli.yahoo.yf.download") as mock_dl:
            result = fetcher.fetch_prices([])
        assert result == {}
        mock_dl.assert_not_called()

    @patch("stonks_cli.yahoo.yf.download")
    def test_single_symbol(self, mock_dl, fetcher: PriceFetcher):
        mock_dl.return_value = _close_df({"AAPL": 150.0})
        assert fetcher.fetch_prices(["AAPL"]) == {"AAPL": 150.0}

    @patch("stonks_cli.yahoo.yf.download")
    def test_multiple_symbols(self, mock_dl, fetcher: PriceFetcher):
        mock_dl.return_value = _close_df({"AAPL": 150.0, "NVDA": 900.0})
        prices = fetcher.fetch_prices(["AAPL", "NVDA"])
        assert prices == {"AAPL": 150.0, "NVDA": 900.0}

    @patch("stonks_cli.yahoo.yf.download")
    def test_normalises_symbols_to_uppercase(self, mock_dl, fetcher: PriceFetcher):
        mock_dl.return_value = _close_df({"AAPL": 150.0})
        prices = fetcher.fetch_prices(["aapl"])
        assert "AAPL" in prices
        # yf.download should receive the uppercased list
        mock_dl.assert_called_once_with(
            tickers=["AAPL"],
            period="1d",
            auto_adjust=True,
            progress=False,
            threads=False,
            session=yf_session(),
        )

    @patch("stonks_cli.yahoo.yf.download")
    def test_returns_empty_dict_on_empty_download(self, mock_dl, fetcher: PriceFetcher):
        mock_dl.return_value = pd.DataFrame()
        assert fetcher.fetch_prices(["AAPL"]) == {}

    @patch("stonks_cli.yahoo.yf.download")
    def test_skips_symbol_with_all_nan_prices(self, mock_dl, fetcher: PriceFetcher):
        idx = pd.to_datetime(["2026-03-10"])
        cols = pd.MultiIndex.from_product([["Close"], ["AAPL", "NVDA"]])
        df = pd.DataFrame([[float("nan"), 900.0]], columns=cols, index=idx)
        mock_dl.return_value = df

        prices = fetcher.fetch_prices(["AAPL", "NVDA"])
        assert "AAPL" not in prices
        assert prices["NVDA"] == pytest.approx(900.0)

    @patch("stonks_cli.yahoo.yf.download")
    def test_skips_unknown_symbol(self, mock_dl, fetcher: PriceFetcher):
        # yfinance simply won't include unknown tickers in the result columns
        mock_dl.return_value = _close_df({"AAPL": 150.0})
        prices = fetcher.fetch_prices(["AAPL", "UNKNOWN"])
        assert prices == {"AAPL": 150.0}
        assert "UNKNOWN" not in prices


_OPEN = "stonks_cli.fetcher.ExchangeSession.is_exchange_open"
_TRADING_DAY = "stonks_cli.fetcher.ExchangeSession.is_trading_day"
_CURRENT_SESSION = "stonks_cli.fetcher.PriceFetcher.current_session"


class TestFetchExtendedPrices:
    @pytest.fixture(autouse=True)
    def _freeze_now(self):
        with patch("stonks_cli.fetcher.pd.Timestamp.now", return_value=_FROZEN_NOW):
            yield

    def test_empty_symbols_returns_empty(self, fetcher: PriceFetcher):
        with patch("stonks_cli.yahoo.yf.download") as mock_dl:
            result = fetcher.fetch_extended_prices([])
        assert result == {}
        mock_dl.assert_not_called()

    @patch(_CURRENT_SESSION, return_value="post")
    @patch("stonks_cli.yahoo.yf.download")
    def test_returns_post_market_price(self, mock_dl, _cs, fetcher: PriceFetcher):
        mock_dl.return_value = _extended_close_df({"AAPL": 170.0})
        result = fetcher.fetch_extended_prices(["AAPL"])
        assert result == {"AAPL": (170.0, "post")}

    @patch(_CURRENT_SESSION, return_value="pre")
    @patch("stonks_cli.yahoo.yf.download")
    def test_returns_pre_market_price(self, mock_dl, _cs, fetcher: PriceFetcher):
        mock_dl.return_value = _extended_close_df({"AAPL": 155.0})
        result = fetcher.fetch_extended_prices(["AAPL"])
        assert result == {"AAPL": (155.0, "pre")}

    @patch(_CURRENT_SESSION, return_value="regular")
    @patch("stonks_cli.yahoo.yf.download")
    def test_returns_regular_price(self, mock_dl, _cs, fetcher: PriceFetcher):
        mock_dl.return_value = _extended_close_df({"AAPL": 160.0})
        result = fetcher.fetch_extended_prices(["AAPL"])
        assert result == {"AAPL": (160.0, "regular")}

    @patch(_CURRENT_SESSION, return_value="closed")
    @patch("stonks_cli.yahoo.yf.download")
    def test_returns_closed_when_exchange_closed(
        self, mock_dl, _cs, fetcher: PriceFetcher
    ):
        mock_dl.return_value = _extended_close_df({"AAPL": 160.0})
        result = fetcher.fetch_extended_prices(["AAPL"])
        assert result == {"AAPL": (160.0, "closed")}

    @patch(_CURRENT_SESSION, return_value="pre")
    @patch("stonks_cli.yahoo.yf.download")
    def test_eu_pre_market(self, mock_dl, _cs, fetcher: PriceFetcher):
        mock_dl.return_value = _extended_close_df({"ASML.AS": 800.0})
        result = fetcher.fetch_extended_prices(["ASML.AS"])
        assert result == {"ASML.AS": (800.0, "pre")}

    @patch(_CURRENT_SESSION, return_value="regular")
    @patch("stonks_cli.yahoo.yf.download")
    def test_eu_regular(self, mock_dl, _cs, fetcher: PriceFetcher):
        mock_dl.return_value = _extended_close_df({"ASML.AS": 800.0})
        result = fetcher.fetch_extended_prices(["ASML.AS"])
        assert result == {"ASML.AS": (800.0, "regular")}

    @patch(_CURRENT_SESSION, return_value="post")
    @patch("stonks_cli.yahoo.yf.download")
    def test_eu_post_market(self, mock_dl, _cs, fetcher: PriceFetcher):
        mock_dl.return_value = _extended_close_df({"ASML.AS": 800.0})
        result = fetcher.fetch_extended_prices(["ASML.AS"])
        assert result == {"ASML.AS": (800.0, "post")}

    @patch(_CURRENT_SESSION, return_value="closed")
    @patch("stonks_cli.yahoo.yf.download")
    def test_eu_closed(self, mock_dl, _cs, fetcher: PriceFetcher):
        mock_dl.return_value = _extended_close_df({"ASML.AS": 800.0})
        result = fetcher.fetch_extended_prices(["ASML.AS"])
        assert result == {"ASML.AS": (800.0, "closed")}

    @patch(_CURRENT_SESSION, return_value="pre")
    @patch("stonks_cli.yahoo.yf.download")
    def test_asia_pre_market(self, mock_dl, _cs, fetcher: PriceFetcher):
        mock_dl.return_value = _extended_close_df({"7203.T": 2000.0})
        result = fetcher.fetch_extended_prices(["7203.T"])
        assert result == {"7203.T": (2000.0, "pre")}

    @patch(_CURRENT_SESSION, return_value="regular")
    @patch("stonks_cli.yahoo.yf.download")
    def test_asia_regular(self, mock_dl, _cs, fetcher: PriceFetcher):
        mock_dl.return_value = _extended_close_df({"7203.T": 2000.0})
        result = fetcher.fetch_extended_prices(["7203.T"])
        assert result == {"7203.T": (2000.0, "regular")}

    @patch(_CURRENT_SESSION, return_value="post")
    @patch("stonks_cli.yahoo.yf.download")
    def test_asia_post_market(self, mock_dl, _cs, fetcher: PriceFetcher):
        mock_dl.return_value = _extended_close_df({"7203.T": 2000.0})
        result = fetcher.fetch_extended_prices(["7203.T"])
        assert result == {"7203.T": (2000.0, "post")}

    @patch(_CURRENT_SESSION, return_value="regular")
    @patch("stonks_cli.yahoo.yf.download")
    def test_crypto_always_regular(self, mock_dl, _cs, fetcher: PriceFetcher):
        mock_dl.return_value = _extended_close_df({"BTC-USD": 50000.0})
        result = fetcher.fetch_extended_prices(["BTC-USD"])
        assert result == {"BTC-USD": (50000.0, "regular")}

    @patch(_CURRENT_SESSION, return_value="regular")
    @patch("stonks_cli.yahoo.yf.download")
    def test_unknown_suffix_falls_back_to_regular(
        self, mock_dl, _cs, fetcher: PriceFetcher
    ):
        mock_dl.return_value = _extended_close_df({"FOO.XX": 100.0})
        result = fetcher.fetch_extended_prices(["FOO.XX"])
        assert result == {"FOO.XX": (100.0, "regular")}

    @patch(_CURRENT_SESSION, return_value="regular")
    @patch("stonks_cli.yahoo.yf.download")
    def test_normalises_symbols_to_uppercase(self, mock_dl, _cs, fetcher: PriceFetcher):
        mock_dl.return_value = _extended_close_df({"AAPL": 160.0})
        result = fetcher.fetch_extended_prices(["aapl"])
        assert "AAPL" in result

    @patch("stonks_cli.yahoo.yf.download")
    def test_empty_download_returns_empty(self, mock_dl, fetcher: PriceFetcher):
        mock_dl.return_value = pd.DataFrame()
        result = fetcher.fetch_extended_prices(["AAPL"])
        assert result == {}

    @patch(_CURRENT_SESSION, return_value="regular")
    @patch("stonks_cli.yahoo.yf.download")
    def test_symbol_missing_from_download_skipped(
        self, mock_dl, _cs, fetcher: PriceFetcher
    ):
        mock_dl.return_value = _extended_close_df({"AAPL": 150.0})
        result = fetcher.fetch_extended_prices(["AAPL", "MSFT"])
        assert "AAPL" in result
        assert "MSFT" not in result

    @patch(_CURRENT_SESSION, return_value="pre")
    @patch("stonks_cli.fetcher.pd.Timestamp.now")
    @patch("stonks_cli.yahoo.yf.download")
    def test_stale_bar_while_exchange_open_returns_stale(
        self, mock_dl, mock_now, _cs, fetcher: PriceFetcher
    ):
        """If the last bar is from a previous day but the exchange should
        be trading, session should be 'stale' -- the price is not live."""
        mock_now.return_value = pd.Timestamp("2026-03-11 10:00:00", tz="UTC")
        yesterday = datetime(2026, 3, 10, 16, 0, tzinfo=_ET)
        mock_dl.return_value = _extended_close_df({"QFIN": 13.29}, yesterday)
        result = fetcher.fetch_extended_prices(["QFIN"])
        assert result == {"QFIN": (13.29, "stale")}

    @patch(_CURRENT_SESSION, return_value="closed")
    @patch("stonks_cli.fetcher.pd.Timestamp.now")
    @patch("stonks_cli.yahoo.yf.download")
    def test_stale_bar_while_exchange_closed_returns_closed(
        self, mock_dl, mock_now, _cs, fetcher: PriceFetcher
    ):
        """If the exchange itself is closed (weekend/holiday), a previous-day
        bar is expected -- session stays 'closed', not 'stale'."""
        mock_now.return_value = pd.Timestamp("2026-03-11 10:00:00", tz="UTC")
        yesterday = datetime(2026, 3, 10, 16, 0, tzinfo=_ET)
        mock_dl.return_value = _extended_close_df({"QFIN": 13.29}, yesterday)
        result = fetcher.fetch_extended_prices(["QFIN"])
        assert result == {"QFIN": (13.29, "closed")}


class TestFetchDailyPricesWithSession:
    @pytest.fixture(autouse=True)
    def _freeze_now(self):
        with patch("stonks_cli.fetcher.pd.Timestamp.now", return_value=_FROZEN_NOW):
            yield

    def test_empty_returns_empty(self, fetcher: PriceFetcher):
        with patch("stonks_cli.yahoo.yf.download") as mock_dl:
            result = fetcher.fetch_daily_prices_with_session([])
        assert result == {}
        mock_dl.assert_not_called()

    @patch(_CURRENT_SESSION, return_value="regular")
    @patch("stonks_cli.yahoo.yf.download")
    def test_today_bar_uses_current_session(self, mock_dl, _cs, fetcher: PriceFetcher):
        mock_dl.return_value = _close_df({"AAPL": 150.0}, date="2026-03-21")
        result = fetcher.fetch_daily_prices_with_session(["AAPL"])
        assert result == {"AAPL": (150.0, "regular")}

    @patch(_CURRENT_SESSION, return_value="regular")
    @patch("stonks_cli.yahoo.yf.download")
    def test_stale_bar_while_open_returns_stale(
        self, mock_dl, _cs, fetcher: PriceFetcher
    ):
        """Daily bar from a previous day while the exchange should be trading
        is the Yahoo-returns-Friday-close case -- must flag as stale."""
        mock_dl.return_value = _close_df({"VUAA.L": 137.5}, date="2026-03-20")
        result = fetcher.fetch_daily_prices_with_session(["VUAA.L"])
        assert result == {"VUAA.L": (137.5, "stale")}

    @patch(_CURRENT_SESSION, return_value="closed")
    @patch("stonks_cli.yahoo.yf.download")
    def test_stale_bar_while_closed_returns_closed(
        self, mock_dl, _cs, fetcher: PriceFetcher
    ):
        mock_dl.return_value = _close_df({"AAPL": 150.0}, date="2026-03-20")
        result = fetcher.fetch_daily_prices_with_session(["AAPL"])
        assert result == {"AAPL": (150.0, "closed")}

    @patch("stonks_cli.yahoo.yf.download")
    def test_empty_download_returns_empty(self, mock_dl, fetcher: PriceFetcher):
        mock_dl.return_value = pd.DataFrame()
        result = fetcher.fetch_daily_prices_with_session(["AAPL"])
        assert result == {}


class TestFetchForexRates:
    def test_base_currency_always_one(self, fetcher: PriceFetcher):
        rates = fetcher.fetch_forex_rates([], base="USD")
        assert rates == {"USD": 1.0}

    def test_only_base_currency_skips_download(self, fetcher: PriceFetcher):
        with patch("stonks_cli.yahoo.yf.download") as mock_dl:
            rates = fetcher.fetch_forex_rates(["USD"], base="USD")
        assert rates == {"USD": 1.0}
        mock_dl.assert_not_called()

    @patch("stonks_cli.yahoo.yf.download")
    def test_single_non_base_currency(self, mock_dl, fetcher: PriceFetcher):
        mock_dl.return_value = _close_df({"EURUSD=X": 1.085})
        rates = fetcher.fetch_forex_rates(["EUR"], base="USD")
        assert rates["USD"] == 1.0
        assert rates["EUR"] == pytest.approx(1.085)

    @patch("stonks_cli.yahoo.yf.download")
    def test_multiple_currencies(self, mock_dl, fetcher: PriceFetcher):
        mock_dl.return_value = _close_df({"EURUSD=X": 1.085, "GBPUSD=X": 1.27})
        rates = fetcher.fetch_forex_rates(["EUR", "GBP"], base="USD")
        assert rates["EUR"] == pytest.approx(1.085)
        assert rates["GBP"] == pytest.approx(1.27)
        assert rates["USD"] == 1.0

    @patch("stonks_cli.yahoo.yf.download")
    def test_uses_correct_yfinance_symbols(self, mock_dl, fetcher: PriceFetcher):
        mock_dl.return_value = _close_df({"EURUSD=X": 1.085})
        fetcher.fetch_forex_rates(["EUR"], base="USD")
        # Direct and inverse pairs are batched so the inverse fallback
        # path doesn't require a second network call.
        mock_dl.assert_called_once_with(
            tickers=["EURUSD=X", "USDEUR=X"],
            period="1d",
            auto_adjust=False,
            progress=False,
            threads=False,
            session=yf_session(),
        )

    @patch("stonks_cli.yahoo.yf.download")
    def test_returns_base_only_on_empty_download(self, mock_dl, fetcher: PriceFetcher):
        mock_dl.return_value = pd.DataFrame()
        rates = fetcher.fetch_forex_rates(["EUR"], base="USD")
        assert rates == {"USD": 1.0}

    @patch("stonks_cli.yahoo.yf.download")
    def test_omits_currency_with_no_data(self, mock_dl, fetcher: PriceFetcher):
        # Only EUR returned, GBP missing from columns -- and the inverse
        # ``USDGBP=X`` lookup also returns nothing, so GBP is dropped.
        mock_dl.return_value = _close_df({"EURUSD=X": 1.085})
        rates = fetcher.fetch_forex_rates(["EUR", "GBP"], base="USD")
        assert "EUR" in rates
        assert "GBP" not in rates

    @patch("stonks_cli.yahoo.yf.download")
    def test_falls_back_to_inverse_pair_when_direct_missing(
        self, mock_dl, fetcher: PriceFetcher
    ):
        # Regression: UAH had no Yahoo entry for ``UAHEUR=X`` so the rate
        # silently dropped, rendering ``N/A`` in the portfolio cash row
        # even though Yahoo did publish the inverse ``EURUAH=X``.  The
        # fetcher now batches direct and inverse pairs in a single call
        # and reciprocates whichever direction Yahoo answered.
        mock_dl.return_value = _close_df({"USDEUR=X": 0.86, "EURUAH=X": 51.68})
        rates = fetcher.fetch_forex_rates(["USD", "UAH"], base="EUR")
        assert rates["EUR"] == 1.0
        assert rates["USD"] == pytest.approx(0.86)
        # 1 / 51.68 -- 1 UAH in EUR
        assert rates["UAH"] == pytest.approx(1.0 / 51.68)

    @patch("stonks_cli.yahoo.yf.download")
    def test_cross_rate_via_usd_when_base_pairs_missing(
        self, mock_dl, fetcher: PriceFetcher
    ):
        # Yahoo has no UAHEUR=X; if EURUAH=X also fails (one request in a
        # sequential batch), the only remaining route is UAH->USD->EUR.
        mock_dl.return_value = _close_df({"UAHUSD=X": 0.0222, "USDEUR=X": 0.89})
        rates = fetcher.fetch_forex_rates(["UAH"], base="EUR")
        assert rates["UAH"] == pytest.approx(0.0222 * 0.89)

    @patch("stonks_cli.yahoo.yf.download")
    def test_cross_rate_uses_reciprocal_of_base_usd_pair(
        self, mock_dl, fetcher: PriceFetcher
    ):
        mock_dl.return_value = _close_df({"UAHUSD=X": 0.0222, "EURUSD=X": 1.12})
        rates = fetcher.fetch_forex_rates(["UAH"], base="EUR")
        assert rates["UAH"] == pytest.approx(0.0222 / 1.12)

    @patch("stonks_cli.yahoo.yf.download")
    def test_cross_symbols_only_requested_for_non_usd_base(
        self, mock_dl, fetcher: PriceFetcher
    ):
        mock_dl.return_value = _close_df({"EURUSD=X": 1.1})
        fetcher.fetch_forex_rates(["EUR"], base="USD")
        tickers = mock_dl.call_args.kwargs["tickers"]
        assert tickers == ["EURUSD=X", "USDEUR=X"]

    @patch("stonks_cli.yahoo.yf.download")
    def test_unresolved_currency_is_logged(
        self, mock_dl, fetcher: PriceFetcher, caplog
    ):
        mock_dl.return_value = _close_df({"USDEUR=X": 0.89})
        with caplog.at_level("WARNING", logger="stonks_cli.fetcher"):
            rates = fetcher.fetch_forex_rates(["USD", "UAH"], base="EUR")
        assert "UAH" not in rates
        assert "No forex rate for UAH -> EUR" in caplog.text

    @patch("stonks_cli.yahoo.yf.download")
    def test_inverse_zero_rate_treated_as_missing(self, mock_dl, fetcher: PriceFetcher):
        # If Yahoo were to return a bogus zero rate for the inverse pair
        # we'd divide by zero -- guard against that and drop the
        # currency rather than emit ``inf``.
        mock_dl.return_value = _close_df({"USDEUR=X": 0.86, "EURUAH=X": 0.0})
        rates = fetcher.fetch_forex_rates(["USD", "UAH"], base="EUR")
        assert "UAH" not in rates

    @patch("stonks_cli.yahoo.yf.download")
    def test_direct_and_inverse_share_one_yfinance_call(
        self, mock_dl, fetcher: PriceFetcher
    ):
        # Direct and inverse symbols are requested together so a portfolio
        # with minor currencies doesn't pay for an extra network round-trip
        # on every price refresh.
        mock_dl.return_value = _close_df({"EURUSD=X": 1.085, "GBPUSD=X": 1.27})
        fetcher.fetch_forex_rates(["EUR", "GBP"], base="USD")
        assert mock_dl.call_count == 1
        tickers = mock_dl.call_args.kwargs["tickers"]
        # Both directions are in the batch so the inverse fallback is
        # available without a follow-up call.
        assert "EURUSD=X" in tickers
        assert "USDEUR=X" in tickers
        assert "GBPUSD=X" in tickers
        assert "USDGBP=X" in tickers


def _make_ticker(exchange_code: str | None, currency: str | None = "USD"):
    """Return a mock yf.Ticker whose history metadata has this exchange/currency."""
    ticker = MagicMock()
    meta = {"exchangeName": exchange_code, "currency": currency}
    ticker.get_history_metadata.return_value = {
        k: v for k, v in meta.items() if v is not None
    }
    return ticker


class TestFetchQuoteInfo:
    def test_returns_exchange_and_currency(self, fetcher: PriceFetcher):
        with patch("stonks_cli.yahoo.yf.Ticker") as mock_ticker:
            mock_ticker.side_effect = lambda sym, session: _make_ticker(
                *{"AAPL": ("NMS", "USD"), "BP.L": ("LSE", "GBp")}[sym]
            )
            result = fetcher.fetch_quote_info(["AAPL", "BP.L", "BTC-USD"])
        assert result == {
            "AAPL": QuoteInfo("NMS", "USD"),
            "BP.L": QuoteInfo("LSE", "GBp"),
        }

    def test_currency_kept_when_exchange_missing(self, fetcher: PriceFetcher):
        with patch("stonks_cli.yahoo.yf.Ticker") as mock_ticker:
            mock_ticker.return_value = _make_ticker(None, "GBp")
            result = fetcher.fetch_quote_info(["BP.L"])
        assert result == {"BP.L": QuoteInfo(None, "GBp")}
        # ...but it has no exchange code.
        with patch("stonks_cli.yahoo.yf.Ticker") as mock_ticker:
            mock_ticker.return_value = _make_ticker(None, "GBp")
            assert _exchanges(fetcher, ["BP.L"]) == {}

    def test_non_string_fields_become_none(self, fetcher: PriceFetcher):
        with patch("stonks_cli.yahoo.yf.Ticker") as mock_ticker:
            mock_ticker.return_value = _make_ticker(MagicMock(), MagicMock())
            assert fetcher.fetch_quote_info(["AAPL"]) == {}

    def test_reuses_worker_threads_across_calls(self, fetcher: PriceFetcher):
        """Each new thread opens its own curl handle and SQLite connection
        under yfinance; a pool per call leaked them on every price refresh
        until a TUI left open for days ran out of file descriptors."""
        import threading

        # Hold both lookups of a call until they run at once, so every
        # call needs two threads.
        barrier = threading.Barrier(2, timeout=5)
        threads: list[threading.Thread] = []
        lock = threading.Lock()

        def _ticker(sym, session):
            with lock:
                threads.append(threading.current_thread())
            barrier.wait()
            return _make_ticker("NMS")

        with patch("stonks_cli.yahoo.yf.Ticker", side_effect=_ticker):
            for _ in range(5):
                fetcher.fetch_quote_info(["AAPL", "MSFT"])
        assert len(threads) == 10
        assert len(set(threads)) <= 2


def _exchanges(fetcher: PriceFetcher, symbols: list[str]) -> dict[str, str]:
    """Return the exchange codes fetch_quote_info found."""
    return {
        sym: info.exchange
        for sym, info in fetcher.fetch_quote_info(symbols).items()
        if info.exchange
    }


class TestFetchExchangeNames:
    def test_empty_symbols_returns_empty(self, fetcher: PriceFetcher):
        with patch("stonks_cli.yahoo.yf.Ticker") as mock_ticker:
            result = _exchanges(fetcher, [])
        assert result == {}
        mock_ticker.assert_not_called()

    def test_crypto_symbols_skipped(self, fetcher: PriceFetcher):
        with patch("stonks_cli.yahoo.yf.Ticker") as mock_ticker:
            result = _exchanges(fetcher, ["BTC-USD", "ETH-EUR"])
        assert result == {}
        mock_ticker.assert_not_called()

    def test_us_symbols_resolved(self, fetcher: PriceFetcher):
        with patch("stonks_cli.yahoo.yf.Ticker") as mock_ticker:
            mock_ticker.side_effect = lambda sym, session: _make_ticker(
                {"AAPL": "NMS", "JPM": "NYQ"}[sym]
            )
            result = _exchanges(fetcher, ["AAPL", "JPM"])
        assert result == {"AAPL": "NMS", "JPM": "NYQ"}

    def test_eu_symbol_resolved(self, fetcher: PriceFetcher):
        with patch("stonks_cli.yahoo.yf.Ticker") as mock_ticker:
            mock_ticker.side_effect = lambda sym, session: _make_ticker(
                {"ASML.AS": "AMS"}[sym]
            )
            result = _exchanges(fetcher, ["ASML.AS"])
        assert result == {"ASML.AS": "AMS"}

    def test_asia_symbol_resolved(self, fetcher: PriceFetcher):
        with patch("stonks_cli.yahoo.yf.Ticker") as mock_ticker:
            mock_ticker.side_effect = lambda sym, session: _make_ticker(
                {"7203.T": "TKY"}[sym]
            )
            result = _exchanges(fetcher, ["7203.T"])
        assert result == {"7203.T": "TKY"}

    def test_mixed_symbols(self, fetcher: PriceFetcher):
        codes = {"AAPL": "NMS", "ASML.AS": "AMS", "7203.T": "TKY"}
        with patch("stonks_cli.yahoo.yf.Ticker") as mock_ticker:
            mock_ticker.side_effect = lambda sym, session: _make_ticker(codes[sym])
            result = _exchanges(fetcher, ["AAPL", "ASML.AS", "7203.T", "BTC-USD"])
        # crypto excluded, equities resolved
        assert result == {"AAPL": "NMS", "ASML.AS": "AMS", "7203.T": "TKY"}
        assert "BTC-USD" not in result

    def test_failed_fetch_omitted(self, fetcher: PriceFetcher):
        def _side(sym, session):
            if sym == "BAD":
                raise RuntimeError("network error")
            return _make_ticker("NMS")

        with patch("stonks_cli.yahoo.yf.Ticker", side_effect=_side):
            result = _exchanges(fetcher, ["AAPL", "BAD"])
        assert "AAPL" in result
        assert "BAD" not in result

    def test_none_code_omitted(self, fetcher: PriceFetcher):
        with patch("stonks_cli.yahoo.yf.Ticker") as mock_ticker:
            mock_ticker.return_value = _make_ticker(None)
            result = _exchanges(fetcher, ["AAPL"])
        assert result == {}


class TestShareClassesAreNotCrypto:
    """A dash alone must not make a ticker crypto (BRK-B, BF-B)."""

    def test_exchange_names_fetched_for_share_classes(self, fetcher: PriceFetcher):
        with patch("stonks_cli.yahoo.yf.Ticker") as mock_ticker:
            mock_ticker.side_effect = lambda sym, session: _make_ticker(
                {"BRK-B": "NYQ", "BF-B": "NYQ"}[sym]
            )
            result = _exchanges(fetcher, ["BRK-B", "BF-B", "BTC-USD"])
        assert result == {"BRK-B": "NYQ", "BF-B": "NYQ"}

    def test_share_class_label_is_exchange(self):
        assert exchange_label("BRK-B", "NYQ") == "NYSE"
        assert exchange_label("BRK-B") == "NYSE/NASDAQ"

    def test_share_class_follows_us_session(self, fetcher: PriceFetcher):
        assert ExchangeSession.hours_for("BRK-B") is not None
        assert ExchangeSession.hours_for("BTC-USD") is None


class TestExchangeLabel:
    def test_crypto_returns_crypto(self):
        assert exchange_label("BTC-USD") == "Crypto"
        assert exchange_label("ETH-EUR") == "Crypto"

    def test_crypto_asset_type_returns_crypto_without_dash(self):
        # CoinGecko IDs have no '-'; asset_type tells us it's crypto.
        assert exchange_label("bitcoin", asset_type="crypto") == "Crypto"
        assert exchange_label("AAPL", asset_type="crypto") == "Crypto"

    def test_us_with_known_code(self):
        assert exchange_label("AAPL", "NMS") == "NASDAQ"
        assert exchange_label("JPM", "NYQ") == "NYSE"

    def test_us_without_code_fallback(self):
        assert exchange_label("AAPL") == "NYSE/NASDAQ"

    def test_eu_suffix_via_yf_code(self):
        assert exchange_label("ASML.AS", "AMS") == "ENX AMS"
        assert exchange_label("HSBA.L", "LSE") == "LSE"

    def test_eu_suffix_fallback_no_code(self):
        assert exchange_label("ASML.AS") == "ENX AMS"

    def test_eu_suffix_unknown_yf_code_falls_back_to_suffix(self):
        # Unknown yfinance code -- suffix label used
        assert exchange_label("ASML.AS", "ZZZZZ") == "ENX AMS"

    def test_asia_suffix_via_yf_code(self):
        assert exchange_label("7203.T", "TKY") == "TSE"
        assert exchange_label("005930.KS", "KRX") == "KRX"

    def test_asia_suffix_fallback_no_code(self):
        assert exchange_label("7203.T") == "TSE"

    def test_unknown_suffix_returns_raw_suffix(self):
        assert exchange_label("FOO.XX") == "XX"


class TestMarketSession:
    _OPEN = dtime(9, 30)
    _CLOSE = dtime(16, 0)
    _ET = zoneinfo.ZoneInfo("America/New_York")

    def test_invalid_timezone_returns_regular(self):
        ts = datetime(2026, 3, 10, 12, 0, tzinfo=self._ET)
        result = ExchangeSession.market_session(
            ts, "Invalid/Timezone", self._OPEN, self._CLOSE
        )
        assert result == "regular"

    def test_pre_session(self):
        ts = datetime(2026, 3, 10, 7, 0, tzinfo=self._ET)
        assert (
            ExchangeSession.market_session(
                ts, "America/New_York", self._OPEN, self._CLOSE
            )
            == "pre"
        )

    def test_regular_session(self):
        ts = datetime(2026, 3, 10, 12, 0, tzinfo=self._ET)
        assert (
            ExchangeSession.market_session(
                ts, "America/New_York", self._OPEN, self._CLOSE
            )
            == "regular"
        )

    def test_post_session(self):
        ts = datetime(2026, 3, 10, 17, 0, tzinfo=self._ET)
        assert (
            ExchangeSession.market_session(
                ts, "America/New_York", self._OPEN, self._CLOSE
            )
            == "post"
        )


class TestIsExchangeOpen:
    _TZ = "America/New_York"
    _OPEN = dtime(9, 30)
    _CLOSE = dtime(16, 0)

    def test_calendar_success_returns_calendar_result(self):
        with patch("stonks_cli.fetcher.ExchangeSession.load_calendar") as mock_cal:
            mock_cal.return_value.is_open_on_minute.return_value = True
            result = ExchangeSession.is_exchange_open(
                self._TZ, self._OPEN, self._CLOSE, "XNYS"
            )
        assert result is True

    def test_calendar_exception_falls_back_to_time_check(self):
        with patch(
            "stonks_cli.fetcher.ExchangeSession.load_calendar", side_effect=LookupError
        ):
            with patch("stonks_cli.exchanges.datetime") as mock_dt:
                mock_now = MagicMock()
                mock_now.weekday.return_value = 0  # Monday
                mock_now.time.return_value = dtime(12, 0)
                mock_dt.now.return_value = mock_now
                result = ExchangeSession.is_exchange_open(
                    self._TZ, self._OPEN, self._CLOSE, "XNYS"
                )
        assert result is True

    def test_weekend_returns_false(self):
        with patch("stonks_cli.exchanges.datetime") as mock_dt:
            mock_now = MagicMock()
            mock_now.weekday.return_value = 6  # Sunday
            mock_dt.now.return_value = mock_now
            result = ExchangeSession.is_exchange_open(self._TZ, self._OPEN, self._CLOSE)
        assert result is False

    def test_weekday_within_hours_returns_true(self):
        with patch("stonks_cli.exchanges.datetime") as mock_dt:
            mock_now = MagicMock()
            mock_now.weekday.return_value = 1  # Tuesday
            mock_now.time.return_value = dtime(12, 0)
            mock_dt.now.return_value = mock_now
            result = ExchangeSession.is_exchange_open(self._TZ, self._OPEN, self._CLOSE)
        assert result is True

    def test_weekday_outside_hours_returns_false(self):
        with patch("stonks_cli.exchanges.datetime") as mock_dt:
            mock_now = MagicMock()
            mock_now.weekday.return_value = 1  # Tuesday
            mock_now.time.return_value = dtime(20, 0)
            mock_dt.now.return_value = mock_now
            result = ExchangeSession.is_exchange_open(self._TZ, self._OPEN, self._CLOSE)
        assert result is False


class TestExchangeCalendarName:
    def test_crypto_returns_none(self):
        assert ExchangeSession.calendar_name_for("BTC-USD") is None

    def test_us_ticker_returns_us_calendar(self):
        from stonks_cli.exchanges import _US_EXCHANGE

        assert ExchangeSession.calendar_name_for("AAPL") == _US_EXCHANGE.calendar_name

    def test_known_suffix_returns_mic(self):
        result = ExchangeSession.calendar_name_for("ASML.AS")
        assert result is not None  # Amsterdam -> XAMS

    def test_unknown_suffix_returns_none(self):
        assert ExchangeSession.calendar_name_for("FOO.XX") is None


class TestFetchExtendedPricesSkipsEmptySeries:
    @patch(_CURRENT_SESSION, return_value="regular")
    @patch("stonks_cli.yahoo.yf.download")
    def test_skips_symbol_with_all_nan_series(
        self, mock_dl, _cs, fetcher: PriceFetcher
    ):
        idx = pd.DatetimeIndex([pd.Timestamp(_REGULAR_TS)])
        cols = pd.MultiIndex.from_product([["Close"], ["AAPL", "NVDA"]])
        df = pd.DataFrame([[float("nan"), 900.0]], columns=cols, index=idx)
        mock_dl.return_value = df

        result = fetcher.fetch_extended_prices(["AAPL", "NVDA"])
        assert "AAPL" not in result
        assert result["NVDA"][0] == pytest.approx(900.0)


class TestFetchForexRatesEmptySeries:
    @patch("stonks_cli.yahoo.yf.download")
    def test_skips_currency_with_all_nan_series(self, mock_dl, fetcher: PriceFetcher):
        idx = pd.to_datetime(["2026-03-10"])
        cols = pd.MultiIndex.from_product([["Close"], ["EURUSD=X", "GBPUSD=X"]])
        df = pd.DataFrame([[float("nan"), 1.27]], columns=cols, index=idx)
        mock_dl.return_value = df

        rates = fetcher.fetch_forex_rates(["EUR", "GBP"], base="USD")
        assert "EUR" not in rates
        assert rates["GBP"] == pytest.approx(1.27)

    @patch("stonks_cli.yahoo.yf.download")
    def test_cross_legs_on_different_dates(self, mock_dl, fetcher: PriceFetcher):
        idx = pd.to_datetime(["2026-03-10", "2026-03-11"])
        cols = pd.MultiIndex.from_product([["Close"], ["UAHUSD=X", "USDEUR=X"]])
        nan = float("nan")
        mock_dl.return_value = pd.DataFrame(
            [[0.025, nan], [nan, 0.8]], columns=cols, index=idx
        )

        rates = fetcher.fetch_forex_rates(["UAH"], base="EUR")
        assert rates["UAH"] == pytest.approx(0.02)


class TestIsTradingDay:
    _TZ = "America/New_York"

    def test_returns_true_when_calendar_says_session(self):
        with patch("stonks_cli.fetcher.ExchangeSession.load_calendar") as mock_cal:
            mock_cal.return_value.is_session.return_value = True
            assert (
                ExchangeSession.is_trading_day(self._TZ, calendar_name="XNYS") is True
            )

    def test_returns_false_when_calendar_says_no_session(self):
        with patch("stonks_cli.fetcher.ExchangeSession.load_calendar") as mock_cal:
            mock_cal.return_value.is_session.return_value = False
            assert (
                ExchangeSession.is_trading_day(self._TZ, calendar_name="XNYS") is False
            )

    def test_calendar_exception_falls_through_to_weekday_check(self):
        with patch(
            "stonks_cli.fetcher.ExchangeSession.load_calendar", side_effect=LookupError
        ):
            with patch("stonks_cli.exchanges.datetime") as mock_dt:
                mock_dt.now.return_value.weekday.return_value = 1  # Tuesday
                assert (
                    ExchangeSession.is_trading_day(self._TZ, calendar_name="XNYS")
                    is True
                )

    def test_weekend_returns_false_without_calendar(self):
        with patch("stonks_cli.exchanges.datetime") as mock_dt:
            mock_dt.now.return_value.weekday.return_value = 6  # Sunday
            assert ExchangeSession.is_trading_day(self._TZ) is False

    def test_weekday_returns_true_without_calendar(self):
        with patch("stonks_cli.exchanges.datetime") as mock_dt:
            mock_dt.now.return_value.weekday.return_value = 2  # Wednesday
            assert ExchangeSession.is_trading_day(self._TZ) is True

    @patch("stonks_cli.exchanges.pd.Timestamp.now")
    def test_real_calendar_recognises_us_memorial_day(self, mock_now):
        # Regression: ``cal.is_session`` requires a tz-naive timestamp, but a
        # prior version passed a tz-aware UTC one and raised ``ValueError``.
        # The except clause then fell through to the weekday check, which
        # happily declared a Monday holiday a trading day.  This test runs
        # the *real* exchange-calendars library to make sure a known US
        # market holiday is detected as a non-trading day.
        mock_now.return_value = pd.Timestamp("2026-05-25 12:00:00", tz="UTC")
        assert ExchangeSession.is_trading_day(self._TZ, calendar_name="XNYS") is False

    @patch("stonks_cli.exchanges.pd.Timestamp.now")
    def test_real_calendar_recognises_ordinary_trading_day(self, mock_now):
        mock_now.return_value = pd.Timestamp("2026-05-26 12:00:00", tz="UTC")
        assert ExchangeSession.is_trading_day(self._TZ, calendar_name="XNYS") is True

    @patch("stonks_cli.exchanges.pd.Timestamp.now")
    def test_real_calendar_uses_exchange_local_date(self, mock_now):
        # 2026-05-26 02:00 UTC == 2026-05-25 22:00 ET -- still Memorial Day
        # in the exchange's local timezone, even though the UTC date has
        # already rolled over to the 26th.  A fix that used the UTC date
        # would look up the 26th (a regular trading day) and return True,
        # masking the holiday.  The correct fix resolves "today" in the
        # exchange's local tz and returns False.
        mock_now.side_effect = lambda tz: pd.Timestamp(
            "2026-05-26 02:00:00", tz="UTC"
        ).astimezone(tz)
        assert ExchangeSession.is_trading_day(self._TZ, calendar_name="XNYS") is False


def _multi_day_close_df(
    prices: dict[str, list[float]],
    dates: list[str] | None = None,
) -> pd.DataFrame:
    """Build a multi-row yfinance-style DataFrame for previous close tests."""
    first_sym = next(iter(prices))
    n = len(prices[first_sym])
    if dates is None:
        dates = (
            pd.date_range(start="2026-03-10", periods=n, freq="D")
            .strftime("%Y-%m-%d")
            .tolist()
        )
    idx = pd.to_datetime(dates)
    cols = pd.MultiIndex.from_product([["Close"], list(prices.keys())])
    data = [[prices[sym][i] for sym in prices] for i in range(n)]
    return pd.DataFrame(data, columns=cols, index=idx)


class TestFetchPreviousCloses:
    def test_empty_symbols_skips_download(self, fetcher: PriceFetcher):
        with patch("stonks_cli.yahoo.yf.download") as mock_dl:
            result = fetcher.fetch_previous_closes([])
        assert result == {}
        mock_dl.assert_not_called()

    @patch("stonks_cli.yahoo.yf.download")
    def test_returns_last_close_before_today(self, mock_dl, fetcher: PriceFetcher):
        # All dates are before today -> last row is the previous close
        mock_dl.return_value = _multi_day_close_df(
            {"AAPL": [148.0, 150.0, 155.0]},
            dates=["2026-03-18", "2026-03-19", "2026-03-20"],
        )
        result = fetcher.fetch_previous_closes(["AAPL"])
        assert result == {"AAPL": 155.0}

    @patch("stonks_cli.yahoo.yf.download")
    def test_excludes_today_row(self, mock_dl, fetcher: PriceFetcher):
        # Last row is today -> should be excluded, return the one before it.
        # Build dates dynamically so the test is not tied to a fixed calendar
        # date (pd.Timestamp("today") is used in production, no mock needed).
        today = pd.Timestamp("today").normalize()
        d0 = (today - pd.Timedelta(days=2)).strftime("%Y-%m-%d")
        d1 = (today - pd.Timedelta(days=1)).strftime("%Y-%m-%d")
        d2 = today.strftime("%Y-%m-%d")
        mock_dl.return_value = _multi_day_close_df(
            {"AAPL": [148.0, 150.0, 155.0]},
            dates=[d0, d1, d2],
        )
        result = fetcher.fetch_previous_closes(["AAPL"])
        assert result == {"AAPL": 150.0}

    @patch("stonks_cli.yahoo.yf.download")
    def test_skips_symbol_with_no_data_before_today(
        self, mock_dl, fetcher: PriceFetcher
    ):
        # Only today's row -> nothing before today
        today = pd.Timestamp("today").normalize().strftime("%Y-%m-%d")
        mock_dl.return_value = _multi_day_close_df({"AAPL": [150.0]}, dates=[today])
        assert fetcher.fetch_previous_closes(["AAPL"]) == {}

    @patch("stonks_cli.yahoo.yf.download")
    def test_returns_empty_on_empty_download(self, mock_dl, fetcher: PriceFetcher):
        mock_dl.return_value = pd.DataFrame()
        assert fetcher.fetch_previous_closes(["AAPL"]) == {}

    @patch("stonks_cli.yahoo.yf.download", side_effect=RuntimeError("race"))
    def test_returns_empty_on_runtime_error(self, _mock, fetcher: PriceFetcher):
        assert fetcher.fetch_previous_closes(["AAPL"]) == {}

    @patch("stonks_cli.yahoo.yf.download")
    def test_single_symbol_returns_series_not_dataframe(
        self, mock_dl, fetcher: PriceFetcher
    ):
        # yfinance returns a Series (not DataFrame) for data["Close"] when
        # only one ticker is requested. Regression test for AttributeError on
        # close.columns.
        idx = pd.to_datetime(["2026-03-18", "2026-03-19", "2026-03-20"])
        close_series = pd.Series([148.0, 150.0, 155.0], index=idx, name="AAPL")
        mock_dl.return_value = pd.DataFrame({"Close": close_series})
        result = fetcher.fetch_previous_closes(["AAPL"])
        assert result == {"AAPL": 155.0}

    @patch("stonks_cli.yahoo.yf.download")
    def test_multi_symbol_missing_ticker_skipped(self, mock_dl, fetcher: PriceFetcher):
        # Multi-ticker requests return a MultiIndex DataFrame; tickers with no
        # data simply won't appear in close.columns and are skipped in the loop.
        mock_dl.return_value = _multi_day_close_df(
            {"AAPL": [148.0, 150.0, 155.0]},
            dates=["2026-03-18", "2026-03-19", "2026-03-20"],
        )
        result = fetcher.fetch_previous_closes(["AAPL", "MISSING"])
        assert result == {"AAPL": 155.0}
        assert "MISSING" not in result


class TestFetchPricesRuntimeError:
    @patch("stonks_cli.yahoo.yf.download", side_effect=RuntimeError("race"))
    def test_returns_empty_dict_on_runtime_error(self, _mock, fetcher: PriceFetcher):
        assert fetcher.fetch_prices(["AAPL"]) == {}


class TestFetchExtendedPricesRuntimeError:
    @patch("stonks_cli.yahoo.yf.download", side_effect=RuntimeError("race"))
    def test_returns_empty_dict_on_runtime_error(self, _mock, fetcher: PriceFetcher):
        assert fetcher.fetch_extended_prices(["AAPL"]) == {}

    @patch(
        "stonks_cli.yahoo.yf.download",
        side_effect=ValueError("cannot reindex on an axis with duplicate labels"),
    )
    def test_returns_empty_dict_on_pandas_concat_error(
        self, _mock, fetcher: PriceFetcher
    ):
        # yf.download() can raise ValueError (or TypeError) when tickers from
        # different exchanges return DataFrames with incompatible index types
        # (e.g. tz-aware daily forex vs tz-naive minute equity bars).
        assert fetcher.fetch_extended_prices(["AAPL", "GBPUSD=X"]) == {}


class TestFetchForexRatesRuntimeError:
    @patch("stonks_cli.yahoo.yf.download", side_effect=RuntimeError("race"))
    def test_returns_base_rate_on_runtime_error(self, _mock, fetcher: PriceFetcher):
        rates = fetcher.fetch_forex_rates(["EUR"], base="USD")
        assert rates == {"USD": 1.0}


class TestCurrentSession:
    def test_crypto_always_regular(self, fetcher: PriceFetcher):
        assert fetcher.current_session("BTC-USD") == "regular"

    @patch(_TRADING_DAY, return_value=False)
    def test_non_trading_day_returns_closed(self, _td, fetcher: PriceFetcher):
        assert fetcher.current_session("AAPL") == "closed"

    # 05:00 ET = 09:00 UTC on a standard-time date -- inside NYSE pre-market
    # (04:00-09:30 ET), so current_session should honour the "pre" label from
    # market_session rather than narrowing it to "closed".
    _US_PRE_UTC = pd.Timestamp("2026-03-10 09:00:00", tz="UTC")
    # 03:00 ET = 07:00 UTC on the same date -- before real pre-market starts.
    _US_BEFORE_PRE_UTC = pd.Timestamp("2026-03-10 07:00:00", tz="UTC")
    # 17:00 ET = 21:00 UTC -- inside NYSE post-market (16:00-20:00 ET).
    _US_POST_UTC = pd.Timestamp("2026-03-10 21:00:00", tz="UTC")
    # 22:00 ET = 02:00 UTC next day -- after post-market has closed.
    _US_AFTER_POST_UTC = pd.Timestamp("2026-03-11 02:00:00", tz="UTC")

    @patch(_TRADING_DAY, return_value=True)
    @patch("stonks_cli.fetcher.ExchangeSession.market_session", return_value="pre")
    @patch("stonks_cli.fetcher.pd.Timestamp.now")
    def test_trading_day_delegates_to_market_session(
        self, mock_now, mock_ms, _td, fetcher: PriceFetcher
    ):
        mock_now.return_value = self._US_PRE_UTC
        result = fetcher.current_session("AAPL")
        assert result == "pre"
        assert mock_ms.called

    @patch(_TRADING_DAY, return_value=True)
    @patch("stonks_cli.fetcher.ExchangeSession.market_session", return_value="pre")
    @patch("stonks_cli.fetcher.pd.Timestamp.now")
    def test_us_before_pre_market_window_returns_closed(
        self, mock_now, _ms, _td, fetcher: PriceFetcher
    ):
        # 03:00 ET is before real pre-market (04:00 ET) even though
        # market_session still reports "pre" (any time before regular open).
        mock_now.return_value = self._US_BEFORE_PRE_UTC
        assert fetcher.current_session("AAPL") == "closed"

    @patch(_TRADING_DAY, return_value=True)
    @patch("stonks_cli.fetcher.ExchangeSession.market_session", return_value="post")
    @patch("stonks_cli.fetcher.pd.Timestamp.now")
    def test_us_inside_post_market_window_returns_post(
        self, mock_now, _ms, _td, fetcher: PriceFetcher
    ):
        mock_now.return_value = self._US_POST_UTC
        assert fetcher.current_session("AAPL") == "post"

    @patch(_TRADING_DAY, return_value=True)
    @patch("stonks_cli.fetcher.ExchangeSession.market_session", return_value="post")
    @patch("stonks_cli.fetcher.pd.Timestamp.now")
    def test_us_after_post_market_window_returns_closed(
        self, mock_now, _ms, _td, fetcher: PriceFetcher
    ):
        # 22:00 ET is past post-market close (20:00 ET); market_session still
        # says "post" because it only knows the regular close.
        mock_now.return_value = self._US_AFTER_POST_UTC
        assert fetcher.current_session("AAPL") == "closed"

    @patch(_TRADING_DAY, return_value=True)
    @patch("stonks_cli.fetcher.ExchangeSession.market_session", return_value="pre")
    def test_non_us_pre_returns_closed(self, _ms, _td, fetcher: PriceFetcher):
        # Non-US exchanges have no extended hours; "pre" should map to "closed"
        # regardless of local time.
        assert fetcher.current_session("6758.T") == "closed"

    @patch(_TRADING_DAY, return_value=True)
    @patch("stonks_cli.fetcher.ExchangeSession.market_session", return_value="post")
    def test_non_us_post_returns_closed(self, _ms, _td, fetcher: PriceFetcher):
        assert fetcher.current_session("IWDA.AS") == "closed"

    @patch(_TRADING_DAY, return_value=True)
    @patch("stonks_cli.fetcher.ExchangeSession.market_session", return_value="regular")
    def test_regular_session_returned_as_regular(self, _ms, _td, fetcher: PriceFetcher):
        # session == "regular" skips the extended-hours guard and returns directly
        assert fetcher.current_session("AAPL") == "regular"


def _history(*closes: float | None) -> pd.DataFrame:
    """Return a daily-history frame with the given Close values."""
    return pd.DataFrame(
        {"Close": closes}, index=pd.date_range("2026-01-05", periods=len(closes))
    )


class TestFetchPriceSingle:
    @staticmethod
    def _quote(mock_ticker, hist: pd.DataFrame, meta: dict | None = None):
        ticker = mock_ticker.return_value
        ticker.history.return_value = hist
        ticker.get_history_metadata.return_value = meta or {}
        return ticker

    def test_returns_last_close_on_success(self, fetcher: PriceFetcher):
        with patch("stonks_cli.yahoo.yf.Ticker") as mock_ticker:
            ticker = self._quote(mock_ticker, _history(170.0, 175.5))
            assert fetcher.fetch_price_single("AAPL") == pytest.approx(175.5)
            mock_ticker.assert_called_once_with("AAPL", session=yf_session())
            # keepna: a missing latest close must stay visible.
            assert ticker.history.call_args.kwargs["keepna"] is True

    def test_missing_latest_close_uses_quote(self, fetcher: PriceFetcher):
        # Regression: fast_info.last_price fell back to regularMarketPrice
        # here; returning the older close would show a stale price.
        with patch("stonks_cli.yahoo.yf.Ticker") as mock_ticker:
            self._quote(
                mock_ticker,
                _history(170.0, float("nan")),
                {"regularMarketPrice": 181.0},
            )
            assert fetcher.fetch_price_single("AAPL") == pytest.approx(181.0)

    def test_no_closes_uses_quote(self, fetcher: PriceFetcher):
        with patch("stonks_cli.yahoo.yf.Ticker") as mock_ticker:
            self._quote(
                mock_ticker, _history(float("nan")), {"regularMarketPrice": 181.0}
            )
            assert fetcher.fetch_price_single("AAPL") == pytest.approx(181.0)

    def test_empty_history_uses_quote(self, fetcher: PriceFetcher):
        with patch("stonks_cli.yahoo.yf.Ticker") as mock_ticker:
            self._quote(mock_ticker, pd.DataFrame(), {"regularMarketPrice": 181.0})
            assert fetcher.fetch_price_single("AAPL") == pytest.approx(181.0)

    def test_missing_latest_close_without_quote_uses_older_close(
        self, fetcher: PriceFetcher
    ):
        with patch("stonks_cli.yahoo.yf.Ticker") as mock_ticker:
            self._quote(mock_ticker, _history(170.0, float("nan")))
            assert fetcher.fetch_price_single("AAPL") == pytest.approx(170.0)

    def test_returns_none_without_closes_or_quote(self, fetcher: PriceFetcher):
        with patch("stonks_cli.yahoo.yf.Ticker") as mock_ticker:
            self._quote(
                mock_ticker, _history(float("nan")), {"regularMarketPrice": None}
            )
            assert fetcher.fetch_price_single("AAPL") is None

    def test_returns_none_for_empty_history(self, fetcher: PriceFetcher):
        with patch("stonks_cli.yahoo.yf.Ticker") as mock_ticker:
            self._quote(mock_ticker, pd.DataFrame())
            assert fetcher.fetch_price_single("AAPL") is None

    def test_returns_none_for_non_positive_close(self, fetcher: PriceFetcher):
        with patch("stonks_cli.yahoo.yf.Ticker") as mock_ticker:
            self._quote(mock_ticker, _history(0.0), {"regularMarketPrice": 0.0})
            assert fetcher.fetch_price_single("AAPL") is None

    def test_returns_none_on_key_error(self, fetcher: PriceFetcher):
        with patch("stonks_cli.yahoo.yf.Ticker", side_effect=KeyError("no data")):
            assert fetcher.fetch_price_single("AAPL") is None

    def test_returns_none_on_type_error(self, fetcher: PriceFetcher):
        # yfinance raises TypeError("'NoneType' object is not subscriptable") when
        # the HTTP response is None (e.g. network failure for illiquid tickers)
        with patch("stonks_cli.yahoo.yf.Ticker", side_effect=TypeError("NoneType")):
            assert fetcher.fetch_price_single("AAPL") is None

    def test_uppercases_symbol(self, fetcher: PriceFetcher):
        with patch("stonks_cli.yahoo.yf.Ticker") as mock_ticker:
            self._quote(mock_ticker, _history(100.0))
            fetcher.fetch_price_single("aapl")
            mock_ticker.assert_called_once_with("AAPL", session=yf_session())

    def test_does_not_touch_deprecated_fast_info(self, fetcher: PriceFetcher):
        # Regression: fast_info is deprecated in yfinance 1.9 and its warning
        # filled the log on every refresh.
        with patch("stonks_cli.yahoo.yf.Ticker") as mock_ticker:
            ticker = mock_ticker.return_value
            type(ticker).fast_info = PropertyMock(
                side_effect=AssertionError("fast_info")
            )
            ticker.history.return_value = _history(100.0)
            ticker.get_history_metadata.return_value = {
                "exchangeName": "NMS",
                "currency": "USD",
            }
            assert fetcher.fetch_price_single("AAPL") == pytest.approx(100.0)
            assert fetcher.fetch_quote_info(["AAPL"]) == {
                "AAPL": QuoteInfo("NMS", "USD")
            }


class TestFetchBestEquityPrices:
    def test_empty_returns_empty(self, fetcher: PriceFetcher):
        assert fetcher.fetch_best_equity_prices([]) == {}

    def test_all_found_in_extended(self, fetcher: PriceFetcher):
        fetcher.fetch_extended_prices = MagicMock(
            return_value={"AAPL": (175.0, "regular")}
        )
        fetcher.fetch_prices = MagicMock(return_value={})
        fetcher.fetch_price_single = MagicMock(return_value=None)

        result = fetcher.fetch_best_equity_prices(["AAPL"])

        assert result == {"AAPL": (175.0, "regular")}
        fetcher.fetch_prices.assert_not_called()
        fetcher.fetch_price_single.assert_not_called()

    def test_batch_fallback_for_missing(self, fetcher: PriceFetcher):
        fetcher.fetch_extended_prices = MagicMock(return_value={})
        fetcher.fetch_daily_prices_with_session = MagicMock(
            return_value={"MSFT": (310.0, "regular")}
        )
        fetcher.fetch_price_single = MagicMock(return_value=None)

        result = fetcher.fetch_best_equity_prices(["MSFT"])

        assert result == {"MSFT": (310.0, "regular")}
        fetcher.fetch_daily_prices_with_session.assert_called_once_with(["MSFT"])
        fetcher.fetch_price_single.assert_not_called()

    def test_batch_fallback_marks_stale(self, fetcher: PriceFetcher):
        """Daily-batch path should surface the stale session from its
        returned tuple so the table can flag the price as non-live."""
        fetcher.fetch_extended_prices = MagicMock(return_value={})
        fetcher.fetch_daily_prices_with_session = MagicMock(
            return_value={"VUAA.L": (137.5, "stale")}
        )
        fetcher.fetch_price_single = MagicMock(return_value=None)

        result = fetcher.fetch_best_equity_prices(["VUAA.L"])

        assert result == {"VUAA.L": (137.5, "stale")}
        fetcher.fetch_price_single.assert_not_called()

    def test_single_fallback_for_missing(self, fetcher: PriceFetcher):
        fetcher.fetch_extended_prices = MagicMock(return_value={})
        fetcher.fetch_daily_prices_with_session = MagicMock(return_value={})
        fetcher.fetch_price_single = MagicMock(return_value=250.0)
        fetcher.current_session = MagicMock(return_value="post")

        result = fetcher.fetch_best_equity_prices(["TSLA"])

        assert result == {"TSLA": (250.0, "post")}
        fetcher.fetch_price_single.assert_called_once_with("TSLA")

    def test_single_fallback_none_omitted(self, fetcher: PriceFetcher):
        fetcher.fetch_extended_prices = MagicMock(return_value={})
        fetcher.fetch_daily_prices_with_session = MagicMock(return_value={})
        fetcher.fetch_price_single = MagicMock(return_value=None)

        result = fetcher.fetch_best_equity_prices(["DEAD"])

        assert "DEAD" not in result

    @pytest.mark.parametrize("bad", [0.0, -1.0, float("inf")])
    @patch(_CURRENT_SESSION, return_value="regular")
    @patch("stonks_cli.yahoo.yf.download")
    def test_unusable_extended_close_falls_through_to_daily(
        self, mock_dl, _cs, bad, fetcher: PriceFetcher
    ):
        """Regression: a 0 minute close counted as found and skipped the
        daily tier; the quote chain then cleared it, leaving N/A."""
        mock_dl.side_effect = [
            _extended_close_df({"AAPL": bad}),
            _close_df({"AAPL": 150.0}, date="2026-03-21"),
        ]
        with patch("stonks_cli.fetcher.pd.Timestamp.now", return_value=_FROZEN_NOW):
            result = fetcher.fetch_best_equity_prices(["AAPL"])
        assert result == {"AAPL": (150.0, "regular")}

    def test_mixed_tiers(self, fetcher: PriceFetcher):
        fetcher.fetch_extended_prices = MagicMock(
            return_value={"AAPL": (175.0, "regular")}
        )
        fetcher.fetch_daily_prices_with_session = MagicMock(
            return_value={"MSFT": (310.0, "regular")}
        )
        fetcher.fetch_price_single = MagicMock(return_value=250.0)
        fetcher.current_session = MagicMock(return_value="post")

        result = fetcher.fetch_best_equity_prices(["AAPL", "MSFT", "TSLA"])

        assert result["AAPL"] == (175.0, "regular")
        assert result["MSFT"] == (310.0, "regular")
        assert result["TSLA"] == (250.0, "post")


def _make_http_response(data: dict, status_code: int = 200) -> MagicMock:
    """Return a mock httpx.Response that returns *data* from .json()."""
    resp = MagicMock(spec=httpx.Response)
    resp.status_code = status_code
    resp.json.return_value = data
    if status_code >= 400:
        resp.raise_for_status.side_effect = httpx.HTTPStatusError(
            f"HTTP {status_code}", request=MagicMock(), response=resp
        )
    else:
        resp.raise_for_status.return_value = None
    return resp


class TestCryptoFetcherResolveIds:
    def _reset(self):
        import stonks_cli.crypto_fetcher as fm

        fm._cg_symbol_to_id.clear()
        fm._cg_coin_list_loaded = False
        return fm

    def test_symbol_resolved_via_bundled_coin_list(self):
        fm = self._reset()
        fm._cg_symbol_to_id["SOL"] = "solana"
        fm._cg_coin_list_loaded = True
        cf = CryptoFetcher()
        assert cf._resolve_ids(["SOL-USD"]) == {"SOL-USD": "solana"}
        fm._cg_symbol_to_id.clear()
        fm._cg_coin_list_loaded = False

    def test_ambiguous_symbol_resolved_via_search(self):
        fm = self._reset()
        fm._cg_coin_list_loaded = True
        cf = CryptoFetcher()
        cf._http = MagicMock()
        cf._http.get.return_value = _make_http_response(
            {"coins": [{"symbol": "BTC", "id": "bitcoin"}]}
        )
        mapping = cf._resolve_ids(["BTC-USD"])
        assert mapping == {"BTC-USD": "bitcoin"}
        fm._cg_symbol_to_id.clear()
        fm._cg_coin_list_loaded = False

    def test_external_id_takes_priority(self):
        fm = self._reset()
        cf = CryptoFetcher()
        mapping = cf._resolve_ids(["BTC-USD"], external_ids={"BTC-USD": "bitcoin"})
        assert mapping == {"BTC-USD": "bitcoin"}
        fm._cg_symbol_to_id.clear()
        fm._cg_coin_list_loaded = False

    def test_unknown_symbol_uses_heuristic(self):
        fm = self._reset()
        fm._cg_coin_list_loaded = True
        cf = CryptoFetcher()
        cf._http = MagicMock()
        cf._http.get.return_value = _make_http_response({"coins": []})
        mapping = cf._resolve_ids(["FOO-USD"])
        assert mapping == {"FOO-USD": "foo"}
        fm._cg_symbol_to_id.clear()
        fm._cg_coin_list_loaded = False

    def test_empty_list(self):
        cf = CryptoFetcher()
        assert cf._resolve_ids([]) == {}

    def test_bare_symbol_resolves_same_as_with_suffix(self):
        """'BTC' resolves identically to 'BTC-USD' (USD implied)."""
        fm = self._reset()
        fm._cg_symbol_to_id["BTC"] = "bitcoin"
        fm._cg_coin_list_loaded = True
        cf = CryptoFetcher()
        assert cf._resolve_ids(["BTC"]) == {"BTC": "bitcoin"}
        assert cf._resolve_ids(["BTC-USD"]) == {"BTC-USD": "bitcoin"}
        fm._cg_symbol_to_id.clear()
        fm._cg_coin_list_loaded = False

    def test_original_symbol_case_preserved_in_result(self):
        """Prices are keyed by the original symbol, not an uppercased copy."""
        fm = self._reset()
        fm._cg_symbol_to_id["BTC"] = "bitcoin"
        fm._cg_coin_list_loaded = True
        cf = CryptoFetcher()
        mapping = cf._resolve_ids(["btc-usd"])
        assert "btc-usd" in mapping
        assert "BTC-USD" not in mapping
        fm._cg_symbol_to_id.clear()
        fm._cg_coin_list_loaded = False

    def test_external_id_lookup_is_case_insensitive(self):
        """external_ids key 'btc-usd' matches symbol 'BTC-USD' and vice-versa."""
        fm = self._reset()
        cf = CryptoFetcher()
        mapping = cf._resolve_ids(["BTC-USD"], external_ids={"btc-usd": "bitcoin"})
        assert mapping == {"BTC-USD": "bitcoin"}
        fm._cg_symbol_to_id.clear()
        fm._cg_coin_list_loaded = False


class TestCryptoFetcherPricesAndChanges:
    @staticmethod
    def _seed_cache():
        """Pre-populate the module cache so _resolve_ids skips API calls."""
        import stonks_cli.crypto_fetcher as fm

        fm._cg_symbol_to_id.clear()
        fm._cg_coin_list_loaded = True
        fm._cg_symbol_to_id.update({"BTC": "bitcoin", "ETH": "ethereum"})
        return fm

    def test_returns_prices_and_prev_closes(self):
        fm = self._seed_cache()
        cf = CryptoFetcher()
        cf._http = MagicMock()
        cf._http.get.return_value = _make_http_response(
            {
                "bitcoin": {"usd": 68000.0, "usd_24h_change": -2.0},
                "ethereum": {"usd": 2000.0, "usd_24h_change": 5.0},
            }
        )
        prices, prev = cf.fetch_prices_and_changes(["BTC-USD", "ETH-USD"])
        assert prices == {
            "BTC-USD": pytest.approx(68000.0),
            "ETH-USD": pytest.approx(2000.0),
        }
        assert prev["BTC-USD"] == pytest.approx(68000.0 / 0.98)
        assert prev["ETH-USD"] == pytest.approx(2000.0 / 1.05)
        fm._cg_symbol_to_id.clear()
        fm._cg_coin_list_loaded = False

    def test_empty_symbols_returns_empty(self):
        cf = CryptoFetcher()
        prices, prev = cf.fetch_prices_and_changes([])
        assert prices == {}
        assert prev == {}

    def test_api_error_returns_empty(self):
        fm = self._seed_cache()
        cf = CryptoFetcher()
        cf._http = MagicMock()
        cf._http.get.return_value = _make_http_response({}, status_code=429)
        prices, prev = cf.fetch_prices_and_changes(["BTC-USD"])
        assert prices == {}
        assert prev == {}
        fm._cg_symbol_to_id.clear()
        fm._cg_coin_list_loaded = False

    def test_missing_change_omits_prev_close(self):
        fm = self._seed_cache()
        cf = CryptoFetcher()
        cf._http = MagicMock()
        cf._http.get.return_value = _make_http_response(
            {"bitcoin": {"usd": 68000.0, "usd_24h_change": None}}
        )
        prices, prev = cf.fetch_prices_and_changes(["BTC-USD"])
        assert prices == {"BTC-USD": pytest.approx(68000.0)}
        assert "BTC-USD" not in prev
        fm._cg_symbol_to_id.clear()
        fm._cg_coin_list_loaded = False
