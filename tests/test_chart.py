"""Tests for the candlestick chart screen and helpers."""

from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest

from stonks_cli.app import PortfolioApp
from stonks_cli.candles import (
    CandleData,
    closest_date_index,
    fetch_bid_ask,
    fetch_candles,
    window_before,
)
from stonks_cli.chart import (
    _Y_SCALE_STEP,
    _ZOOM_LEVELS,
    CandleChartScreen,
    _format_date_labels,
    _nice_yticks,
)
from tests.helpers import make_app


def _recent_cursor_date(days_ago: int = 30) -> str:
    """Return a ``YYYY-MM-DD HH:MM`` cursor date *days_ago* days before today.

    Tests that exercise zoom retention need a cursor that stays inside the
    intraday-bars retention window (60 days for 5m/15m).  Hardcoding a date
    silently rots; computing it relative to ``datetime.now()`` keeps the test
    valid forever.
    """
    return (datetime.now() - timedelta(days=days_ago)).strftime("%Y-%m-%d %H:%M")


# ---------------------------------------------------------------------------
# _nice_yticks
# ---------------------------------------------------------------------------


class TestNiceYticks:
    def test_empty_input(self):
        vals, labels = _nice_yticks([])
        assert vals == []
        assert labels == []

    def test_single_value(self):
        vals, labels = _nice_yticks([150.0])
        assert vals == [150.0]
        assert labels == ["150.0"]

    def test_equal_values(self):
        vals, labels = _nice_yticks([100.0, 100.0])
        assert vals == [100.0]

    def test_integer_step_labels(self):
        vals, labels = _nice_yticks([100.0, 200.0])
        assert all(v >= 100.0 for v in vals)
        assert all(v <= 200.0 for v in vals)
        # Integer step -> labels should be integer strings
        assert all("." not in lbl for lbl in labels)

    def test_small_values_use_decimals(self):
        vals, labels = _nice_yticks([1.01, 1.09])
        assert len(vals) > 0
        assert any("." in lbl for lbl in labels)

    def test_returns_monotonically_increasing(self):
        vals, _ = _nice_yticks([50.0, 150.0, 100.0, 80.0])
        assert vals == sorted(vals)

    def test_clamps_to_positive_when_used_with_max(self):
        # Caller passes max(0, mid-half) -- verify _nice_yticks handles 0.0 input
        vals, _ = _nice_yticks([0.0, 100.0])
        assert vals[0] >= 0.0


# ---------------------------------------------------------------------------
# closest_date_index
# ---------------------------------------------------------------------------


class TestClosestDateIndex:
    DATES = ["2025-01-01", "2025-01-02", "2025-01-03", "2025-01-05"]

    def test_exact_match(self):
        assert closest_date_index(self.DATES, "2025-01-02") == 1

    def test_before_first(self):
        assert closest_date_index(self.DATES, "2024-12-31") == 0

    def test_after_last(self):
        assert closest_date_index(self.DATES, "2025-12-31") == 3

    def test_between_values_returns_lower(self):
        # "2025-01-04" is between index 2 and 3; bisect gives 3, neighbour check
        result = closest_date_index(self.DATES, "2025-01-04")
        assert result in (2, 3)

    def test_empty_list_returns_zero(self):
        # bisect on empty list returns 0, then idx==0 branch hits
        assert closest_date_index([], "2025-01-01") == 0


# ---------------------------------------------------------------------------
# _format_date_labels
# ---------------------------------------------------------------------------


class TestFormatDateLabels:
    DATES = ["2025-03-15 09:30", "2025-03-15 14:00", "2025-04-01 00:00"]

    def test_intraday_formats(self):
        for interval in ("1m", "2m", "5m", "15m", "1h"):
            labels = _format_date_labels(self.DATES, interval)
            assert labels[0] == "03-15 09:30"

    def test_weekly_format(self):
        labels = _format_date_labels(self.DATES, "1wk")
        assert labels[0] == "2025-03-15"

    def test_daily_format(self):
        labels = _format_date_labels(self.DATES, "1d")
        assert labels[0] == "2025-03-15"


# ---------------------------------------------------------------------------
# fetch_candles
# ---------------------------------------------------------------------------


class TestFetchCandles:
    @pytest.fixture(autouse=True)
    def _mock_yf(self):
        with patch("stonks_cli.yahoo.yf.Ticker") as mock_cls:
            self.mock_ticker = MagicMock()
            mock_cls.return_value = self.mock_ticker
            yield

    def _make_hist(self, n=3):
        idx = pd.date_range("2025-03-01", periods=n, freq="1min", tz="UTC")
        return pd.DataFrame(
            {
                "Open": [100.0] * n,
                "High": [105.0] * n,
                "Low": [98.0] * n,
                "Close": [102.0] * n,
                "Volume": [1000.0] * n,
            },
            index=idx,
        )

    def test_basic_fetch(self):
        self.mock_ticker.history.return_value = self._make_hist(3)

        data = fetch_candles("AAPL", "1d", "1m")

        assert len(data) == 3
        assert data.bid is None  # bid/ask fetched separately via fetch_bid_ask
        assert data.ask is None
        assert data.last == 102.0

    def test_empty_history_returns_empty(self):
        self.mock_ticker.history.return_value = pd.DataFrame()

        data = fetch_candles("AAPL", "1d", "1m")

        assert len(data) == 0
        assert data.bid is None
        assert data.ask is None

    def test_missing_volume_defaults_to_zero(self):
        idx = pd.date_range("2025-03-01", periods=1, freq="1min", tz="UTC")
        hist = pd.DataFrame(
            {"Open": [100.0], "High": [101.0], "Low": [99.0], "Close": [100.5]},
            index=idx,
        )
        self.mock_ticker.history.return_value = hist

        data = fetch_candles("AAPL", "1d", "1m")

        assert data.volumes[0] == 0.0

    def test_dates_formatted_correctly(self):
        self.mock_ticker.history.return_value = self._make_hist(1)

        data = fetch_candles("AAPL", "1d", "1m")

        assert data.dates[0].startswith("2025-03-01")
        assert len(data.dates[0]) == 16  # "YYYY-MM-DD HH:MM"


class TestFetchBidAsk:
    def setup_method(self):
        patcher = patch("stonks_cli.yahoo.yf.Ticker")
        self.mock_yf = patcher.start()
        self.mock_ticker = MagicMock()
        self.mock_yf.return_value = self.mock_ticker
        self.addCleanup = patcher.stop

    def test_returns_bid_ask(self):
        self.mock_ticker.info = {"bid": 101.5, "ask": 102.5}
        bid, ask = fetch_bid_ask("AAPL")
        assert bid == 101.5
        assert ask == 102.5

    @pytest.mark.parametrize("bad", [0, 0.0, float("nan"), None, "n/a"])
    def test_unusable_bid_or_ask_is_none(self, bad):
        # Regression: Yahoo reports bid 0 outside market hours, which showed
        # as "Bid: 0.00" with a spread equal to the ask.
        self.mock_ticker.info = {"bid": bad, "ask": 102.5}
        assert fetch_bid_ask("AAPL") == (None, 102.5)

    def test_returns_none_on_exception(self):
        type(self.mock_ticker).info = property(
            lambda self: (_ for _ in ()).throw(Exception("network error"))
        )
        bid, ask = fetch_bid_ask("AAPL")
        assert bid is None
        assert ask is None


# ---------------------------------------------------------------------------
# CandleChartScreen -- unit tests (no app)
# ---------------------------------------------------------------------------


class TestCandleChartScreenInit:
    def test_symbol_uppercased(self):
        screen = CandleChartScreen("nvda")
        assert screen._symbol == "NVDA"

    def test_default_zoom(self):
        screen = CandleChartScreen("AAPL")
        assert screen._zoom_idx == 2  # "5D 5m"

    def test_initial_cursor(self):
        screen = CandleChartScreen("AAPL")
        assert screen._cursor == -1

    def test_initial_y_scale(self):
        screen = CandleChartScreen("AAPL")
        assert screen._y_scale == 1.0

    def test_bindings_include_navigation(self):
        screen = CandleChartScreen("AAPL")
        keys = [b.key for b in screen.BINDINGS]
        assert "left" in keys
        assert "right" in keys
        assert "escape" in keys
        assert "up" in keys
        assert "down" in keys

    def test_refresh_timer_initially_none(self):
        screen = CandleChartScreen("AAPL")
        assert screen._refresh_timer is None


class TestCandleChartScreenCursor:
    def _make_screen(self, n=5) -> CandleChartScreen:
        screen = CandleChartScreen("AAPL")
        screen._data = CandleData(
            dates=[f"2025-03-{i + 1:02d} 09:30" for i in range(n)],
            opens=[100.0] * n,
            highs=[105.0] * n,
            lows=[98.0] * n,
            closes=[102.0] * n,
            volumes=[1000.0] * n,
        )
        return screen

    def test_resolved_cursor_negative_returns_last(self):
        screen = self._make_screen(5)
        screen._cursor = -1
        assert screen._resolved_cursor() == 4

    def test_resolved_cursor_explicit(self):
        screen = self._make_screen(5)
        screen._cursor = 2
        assert screen._resolved_cursor() == 2

    def test_resolved_cursor_clamps_to_last(self):
        screen = self._make_screen(5)
        screen._cursor = 99
        assert screen._resolved_cursor() == 4

    def test_resolved_cursor_empty_data(self):
        screen = CandleChartScreen("AAPL")
        assert screen._resolved_cursor() == 0

    def test_action_cursor_left_decrements(self):
        screen = self._make_screen(5)
        screen._cursor = 3
        with patch.object(screen, "_redraw"):
            screen.action_cursor_left()
        assert screen._cursor == 2

    def test_action_cursor_left_at_start_no_change(self):
        screen = self._make_screen(5)
        screen._cursor = 0
        with patch.object(screen, "_redraw"):
            screen.action_cursor_left()
        assert screen._cursor == 0

    def test_action_cursor_right_increments(self):
        screen = self._make_screen(5)
        screen._cursor = 2
        with patch.object(screen, "_redraw"):
            screen.action_cursor_right()
        assert screen._cursor == 3

    def test_action_cursor_right_at_end_no_change(self):
        screen = self._make_screen(5)
        screen._cursor = 4
        with patch.object(screen, "_redraw"):
            screen.action_cursor_right()
        assert screen._cursor == 4

    def test_action_cursor_home(self):
        screen = self._make_screen(5)
        screen._cursor = 4
        with patch.object(screen, "_redraw"):
            screen.action_cursor_home()
        assert screen._cursor == 0

    def test_action_cursor_end(self):
        screen = self._make_screen(5)
        screen._cursor = 2
        with patch.object(screen, "_redraw"):
            screen.action_cursor_end()
        assert screen._cursor == -1

    def test_cursor_date_returns_date_string(self):
        screen = self._make_screen(5)
        screen._cursor = 2
        assert screen._cursor_date() == "2025-03-03 09:30"

    def test_cursor_date_empty_returns_none(self):
        screen = CandleChartScreen("AAPL")
        assert screen._cursor_date() is None


class TestCandleChartScreenZoom:
    def test_zoom_in_decrements_index(self):
        screen = CandleChartScreen("AAPL")
        screen._zoom_idx = 3
        screen._data = CandleData(
            dates=[_recent_cursor_date()],  # within 5m retention window
            opens=[100.0],
            highs=[105.0],
            lows=[98.0],
            closes=[102.0],
            volumes=[1000.0],
        )
        with patch.object(screen, "_load_data"), patch.object(screen, "_restart_timer"):
            screen.action_zoom_in()
        assert screen._zoom_idx == 2

    def test_zoom_in_blocked_outside_retention(self):
        """Zoom-in is blocked when cursor date exceeds the new interval's retention."""
        screen = CandleChartScreen("AAPL")
        screen._zoom_idx = 3  # 1M 15m; zoom-in targets 5D 5m (5m, 60-day retention)
        screen._data = CandleData(
            dates=["2022-01-10 09:30"],  # ~4 years ago, outside 60-day retention
            opens=[100.0],
            highs=[105.0],
            lows=[98.0],
            closes=[102.0],
            volumes=[1000.0],
        )
        with (
            patch.object(screen, "_load_data") as mock_load,
            patch.object(screen, "_restart_timer"),
        ):
            screen.action_zoom_in()
        assert screen._zoom_idx == 3  # unchanged
        mock_load.assert_not_called()

    def test_zoom_in_at_minimum_no_change(self):
        screen = CandleChartScreen("AAPL")
        screen._zoom_idx = 0
        with patch.object(screen, "_load_data"), patch.object(screen, "_restart_timer"):
            screen.action_zoom_in()
        assert screen._zoom_idx == 0

    def test_zoom_out_increments_index(self):
        screen = CandleChartScreen("AAPL")
        screen._zoom_idx = 3
        screen._data = CandleData(
            dates=["2025-03-01 09:30"],
            opens=[100.0],
            highs=[105.0],
            lows=[98.0],
            closes=[102.0],
            volumes=[1000.0],
        )
        with patch.object(screen, "_load_data"), patch.object(screen, "_restart_timer"):
            screen.action_zoom_out()
        assert screen._zoom_idx == 4

    def test_zoom_out_at_maximum_no_change(self):
        screen = CandleChartScreen("AAPL")
        screen._zoom_idx = len(_ZOOM_LEVELS) - 1
        with patch.object(screen, "_load_data"), patch.object(screen, "_restart_timer"):
            screen.action_zoom_out()
        assert screen._zoom_idx == len(_ZOOM_LEVELS) - 1

    def test_zoom_passes_cursor_date_to_load_data(self):
        screen = CandleChartScreen("AAPL")
        screen._zoom_idx = 3
        cursor_date = _recent_cursor_date()
        screen._data = CandleData(
            dates=[cursor_date],
            opens=[100.0],
            highs=[105.0],
            lows=[98.0],
            closes=[102.0],
            volumes=[1000.0],
        )
        with (
            patch.object(screen, "_load_data") as mock_load,
            patch.object(screen, "_restart_timer"),
        ):
            screen.action_zoom_in()
        mock_load.assert_called_once_with(cursor_date)

    def test_zoom_restarts_timer(self):
        screen = CandleChartScreen("AAPL")
        screen._zoom_idx = 3
        screen._data = CandleData(
            dates=[_recent_cursor_date()],
            opens=[100.0],
            highs=[105.0],
            lows=[98.0],
            closes=[102.0],
            volumes=[1000.0],
        )
        with (
            patch.object(screen, "_load_data"),
            patch.object(screen, "_restart_timer") as mock_restart,
        ):
            screen.action_zoom_in()
        mock_restart.assert_called_once()


class TestCandleChartScreenYScale:
    def test_y_expand_multiplies_scale(self):
        screen = CandleChartScreen("AAPL")
        with patch.object(screen, "_redraw"):
            screen.action_y_expand()
        assert screen._y_scale == pytest.approx(_Y_SCALE_STEP)

    def test_y_squeeze_divides_scale(self):
        screen = CandleChartScreen("AAPL")
        with patch.object(screen, "_redraw"):
            screen.action_y_squeeze()
        assert screen._y_scale == pytest.approx(1.0 / _Y_SCALE_STEP)

    def test_y_squeeze_floor(self):
        screen = CandleChartScreen("AAPL")
        screen._y_scale = 0.06
        with patch.object(screen, "_redraw"):
            screen.action_y_squeeze()
        assert screen._y_scale == pytest.approx(0.05)

    def test_y_expand_then_squeeze_returns_to_one(self):
        screen = CandleChartScreen("AAPL")
        with patch.object(screen, "_redraw"):
            screen.action_y_expand()
            screen.action_y_squeeze()
        assert screen._y_scale == pytest.approx(1.0)

    def test_y_expand_triggers_redraw(self):
        screen = CandleChartScreen("AAPL")
        with patch.object(screen, "_redraw") as mock_redraw:
            screen.action_y_expand()
        mock_redraw.assert_called_once()

    def test_y_squeeze_triggers_redraw(self):
        screen = CandleChartScreen("AAPL")
        with patch.object(screen, "_redraw") as mock_redraw:
            screen.action_y_squeeze()
        mock_redraw.assert_called_once()


class TestApplyData:
    def _make_screen(self) -> CandleChartScreen:
        screen = CandleChartScreen("AAPL")
        return screen

    def test_apply_data_stores_data(self):
        screen = self._make_screen()
        data = CandleData(
            dates=["2025-03-01 09:30", "2025-03-02 09:30"],
            opens=[100.0, 101.0],
            highs=[105.0, 106.0],
            lows=[98.0, 99.0],
            closes=[102.0, 103.0],
            volumes=[1000.0, 2000.0],
        )
        with patch.object(screen, "_redraw"):
            screen._apply_data(data)
        assert screen._data is data

    def test_apply_data_snaps_cursor_to_zoom_target(self):
        screen = self._make_screen()
        data = CandleData(
            dates=["2025-03-01 09:30", "2025-03-02 09:30", "2025-03-03 09:30"],
            opens=[100.0] * 3,
            highs=[105.0] * 3,
            lows=[98.0] * 3,
            closes=[102.0] * 3,
            volumes=[1000.0] * 3,
        )
        with patch.object(screen, "_redraw"):
            screen._apply_data(data, zoom_target="2025-03-02 09:30")
        assert screen._cursor == 1

    def test_apply_data_clamps_cursor_if_out_of_range(self):
        screen = self._make_screen()
        screen._cursor = 99
        data = CandleData(
            dates=["2025-03-01 09:30", "2025-03-02 09:30"],
            opens=[100.0] * 2,
            highs=[105.0] * 2,
            lows=[98.0] * 2,
            closes=[102.0] * 2,
            volumes=[1000.0] * 2,
        )
        with patch.object(screen, "_redraw"):
            screen._apply_data(data)
        assert screen._cursor == 1

    def test_apply_data_discards_stale_zoom_idx(self):
        screen = self._make_screen()
        screen._zoom_idx = 4  # current zoom level
        data = CandleData(
            dates=["2025-03-01 09:30"],
            opens=[100.0],
            highs=[105.0],
            lows=[98.0],
            closes=[102.0],
            volumes=[1000.0],
        )
        original_data = screen._data
        with patch.object(screen, "_redraw") as mock_redraw:
            # zoom_idx=3 does not match current _zoom_idx=4 -> discard
            screen._apply_data(data, zoom_idx=3)
        assert screen._data is original_data  # not replaced
        mock_redraw.assert_not_called()

    def test_apply_data_calls_redraw(self):
        screen = self._make_screen()
        data = CandleData(
            dates=["2025-03-01 09:30"],
            opens=[100.0],
            highs=[105.0],
            lows=[98.0],
            closes=[102.0],
            volumes=[1000.0],
        )
        with patch.object(screen, "_redraw") as mock_redraw:
            screen._apply_data(data)
        mock_redraw.assert_called_once()


class TestZoomLevels:
    def test_all_levels_have_five_fields(self):
        for level in _ZOOM_LEVELS:
            assert len(level) == 5

    def test_refresh_seconds_decrease_with_zoom_in(self):
        """Finer zoom levels should refresh more frequently."""
        refresh_times = [level[4] for level in _ZOOM_LEVELS]
        assert refresh_times == sorted(refresh_times)

    def test_all_refresh_seconds_positive(self):
        for level in _ZOOM_LEVELS:
            assert level[4] > 0


# ---------------------------------------------------------------------------
# CandleData methods: _ohlcv_fields, prepend, append_from
# ---------------------------------------------------------------------------


def _make_candle_data(n: int = 3, start_close: float = 100.0) -> CandleData:
    return CandleData(
        dates=[f"2025-03-{i + 1:02d} 09:30" for i in range(n)],
        opens=[start_close] * n,
        highs=[start_close + 5] * n,
        lows=[start_close - 2] * n,
        closes=[start_close + 1] * n,
        volumes=[1000.0 * (i + 1) for i in range(n)],
    )


class TestCandleDataMethods:
    def test_ohlcv_fields_returns_all_six_lists(self):
        data = _make_candle_data(2)
        fields = data._ohlcv_fields()
        assert len(fields) == 6
        assert fields[0] is data.dates
        assert fields[5] is data.volumes

    def test_prepend_adds_candles_at_front(self):
        data = _make_candle_data(3)
        older = CandleData(
            dates=["2025-02-26 09:30", "2025-02-27 09:30"],
            opens=[90.0, 91.0],
            highs=[95.0, 96.0],
            lows=[88.0, 89.0],
            closes=[92.0, 93.0],
            volumes=[500.0, 600.0],
        )
        data.prepend(older, 2)
        assert data.dates[0] == "2025-02-26 09:30"
        assert data.dates[1] == "2025-02-27 09:30"
        assert len(data.dates) == 5

    def test_prepend_with_n_less_than_other_length(self):
        data = _make_candle_data(3)
        older = CandleData(
            dates=["2025-02-25 09:30", "2025-02-26 09:30"],
            opens=[90.0, 91.0],
            highs=[95.0, 96.0],
            lows=[88.0, 89.0],
            closes=[92.0, 93.0],
            volumes=[500.0, 600.0],
        )
        data.prepend(older, 1)  # only prepend first 1
        assert data.dates[0] == "2025-02-25 09:30"
        assert len(data.dates) == 4

    def test_append_from_adds_candles_at_end(self):
        data = _make_candle_data(2)
        new_candles = [
            ("2025-03-10 09:30", 105.0, 110.0, 103.0, 108.0, 2000.0),
            ("2025-03-11 09:30", 108.0, 112.0, 106.0, 111.0, 2100.0),
        ]
        data.append_from(new_candles)
        assert data.dates[-1] == "2025-03-11 09:30"
        assert len(data.dates) == 4
        assert data.closes[-1] == 111.0

    def test_append_from_empty_list_no_change(self):
        data = _make_candle_data(2)
        original_len = len(data)
        data.append_from([])
        assert len(data) == original_len


# ---------------------------------------------------------------------------
# _draw_candles -- pure function, uses a mock plt
# ---------------------------------------------------------------------------


class TestDrawCandles:
    def _make_plt(self):
        plt = MagicMock()
        return plt

    def test_draw_candles_calls_plot_for_up_candles(self):
        from stonks_cli.chart import _draw_candles

        data = CandleData(
            dates=["2025-03-01 09:30"],
            opens=[100.0],
            highs=[105.0],
            lows=[98.0],
            closes=[102.0],  # close > open => up candle
            volumes=[1000.0],
        )
        plt = self._make_plt()
        _draw_candles(plt, data)
        assert plt.plot.called

    def test_draw_candles_calls_plot_for_down_candles(self):
        from stonks_cli.chart import _draw_candles

        data = CandleData(
            dates=["2025-03-01 09:30"],
            opens=[105.0],
            highs=[107.0],
            lows=[98.0],
            closes=[99.0],  # close < open => down candle
            volumes=[1000.0],
        )
        plt = self._make_plt()
        _draw_candles(plt, data)
        assert plt.plot.called

    def test_draw_candles_mixed_up_and_down(self):
        from stonks_cli.chart import _draw_candles

        data = CandleData(
            dates=["2025-03-01 09:30", "2025-03-02 09:30"],
            opens=[100.0, 105.0],
            highs=[107.0, 110.0],
            lows=[98.0, 99.0],
            closes=[104.0, 102.0],  # up, then down
            volumes=[1000.0, 2000.0],
        )
        plt = self._make_plt()
        _draw_candles(plt, data)
        # Should have called plot multiple times (wicks + bodies)
        assert plt.plot.call_count >= 2

    def test_draw_candles_empty_data_no_plot(self):
        from stonks_cli.chart import _draw_candles

        data = CandleData()
        plt = self._make_plt()
        _draw_candles(plt, data)
        plt.plot.assert_not_called()


# ---------------------------------------------------------------------------
# fetch_candles with start/end date range
# ---------------------------------------------------------------------------


class TestFetchCandlesWithDateRange:
    @pytest.fixture(autouse=True)
    def _mock_yf(self):
        with patch("stonks_cli.yahoo.yf.Ticker") as mock_cls:
            self.mock_ticker = MagicMock()
            mock_cls.return_value = self.mock_ticker
            yield

    def _make_hist(self, n=2):
        idx = pd.date_range("2025-03-01", periods=n, freq="1D", tz="UTC")
        return pd.DataFrame(
            {
                "Open": [100.0] * n,
                "High": [105.0] * n,
                "Low": [98.0] * n,
                "Close": [102.0] * n,
                "Volume": [1000.0] * n,
            },
            index=idx,
        )

    def test_fetch_with_start_and_end(self):
        self.mock_ticker.history.return_value = self._make_hist(2)
        data = fetch_candles("AAPL", "1y", "1d", start="2025-03-01", end="2025-03-03")
        assert len(data) == 2
        assert data.last == 102.0

    def test_fetch_with_start_and_end_sets_last(self):
        """data.last is set when closes are non-empty."""
        self.mock_ticker.history.return_value = self._make_hist(3)
        data = fetch_candles("AAPL", "1y", "1d", start="2025-01-01", end="2025-04-01")
        assert data.last == 102.0


# ---------------------------------------------------------------------------
# _prepend_data and _append_data (pure unit tests, no app)
# ---------------------------------------------------------------------------


class TestPrependData:
    def _make_screen(self) -> CandleChartScreen:
        screen = CandleChartScreen("AAPL")
        screen._data = _make_candle_data(3)
        return screen

    def test_prepend_data_adds_older_candles(self):
        screen = self._make_screen()
        older = CandleData(
            dates=["2025-02-26 09:30", "2025-02-27 09:30"],
            opens=[90.0, 91.0],
            highs=[95.0, 96.0],
            lows=[88.0, 89.0],
            closes=[92.0, 93.0],
            volumes=[500.0, 600.0],
        )
        with patch.object(screen, "_redraw"):
            screen._prepend_data(older)
        assert screen._data.dates[0] == "2025-02-26 09:30"
        assert screen._prefetching is False

    def test_prepend_data_shifts_cursor(self):
        screen = self._make_screen()
        screen._cursor = 1
        older = CandleData(
            dates=["2025-02-26 09:30"],
            opens=[90.0],
            highs=[95.0],
            lows=[88.0],
            closes=[92.0],
            volumes=[500.0],
        )
        with patch.object(screen, "_redraw"):
            screen._prepend_data(older)
        assert screen._cursor == 2  # shifted by n_new=1

    def test_prepend_data_no_change_if_no_new_dates_before_current(self):
        screen = self._make_screen()
        original_first = screen._data.dates[0]
        later = CandleData(
            dates=["2025-03-10 09:30"],  # after current first date
            opens=[110.0],
            highs=[115.0],
            lows=[108.0],
            closes=[112.0],
            volumes=[500.0],
        )
        with patch.object(screen, "_redraw") as mock_redraw:
            screen._prepend_data(later)
        mock_redraw.assert_not_called()
        assert screen._data.dates[0] == original_first

    def test_prepend_data_empty_new_data(self):
        screen = self._make_screen()
        with patch.object(screen, "_redraw") as mock_redraw:
            screen._prepend_data(CandleData())
        mock_redraw.assert_not_called()

    def test_prepend_data_empty_existing_data(self):
        screen = CandleChartScreen("AAPL")
        screen._data = CandleData()
        older = _make_candle_data(2)
        with patch.object(screen, "_redraw") as mock_redraw:
            screen._prepend_data(older)
        mock_redraw.assert_not_called()


class TestAppendData:
    def _make_screen(self) -> CandleChartScreen:
        screen = CandleChartScreen("AAPL")
        screen._data = _make_candle_data(3)
        return screen

    def test_append_data_adds_newer_candles(self):
        screen = self._make_screen()
        newer = CandleData(
            dates=["2025-03-10 09:30", "2025-03-11 09:30"],
            opens=[110.0, 111.0],
            highs=[115.0, 116.0],
            lows=[108.0, 109.0],
            closes=[112.0, 113.0],
            volumes=[1500.0, 1600.0],
        )
        with patch.object(screen, "_redraw"):
            screen._append_data(newer)
        assert "2025-03-10 09:30" in screen._data.dates
        assert screen._prefetching is False

    def test_append_data_deduplicates_dates(self):
        """Candles with dates at or before the current last are excluded."""
        screen = self._make_screen()
        last_date = screen._data.dates[-1]
        # These candles overlap with existing data
        overlap = CandleData(
            dates=[last_date, "2025-03-10 09:30"],  # first is duplicate
            opens=[100.0, 110.0],
            highs=[105.0, 115.0],
            lows=[98.0, 108.0],
            closes=[102.0, 112.0],
            volumes=[1000.0, 1500.0],
        )
        orig_len = len(screen._data)
        with patch.object(screen, "_redraw"):
            screen._append_data(overlap)
        # Only "2025-03-10" should have been added
        assert len(screen._data) == orig_len + 1

    def test_append_data_empty_new_data(self):
        screen = self._make_screen()
        with patch.object(screen, "_redraw") as mock_redraw:
            screen._append_data(CandleData())
        mock_redraw.assert_not_called()

    def test_append_data_empty_existing_data(self):
        screen = CandleChartScreen("AAPL")
        screen._data = CandleData()
        with patch.object(screen, "_redraw") as mock_redraw:
            screen._append_data(_make_candle_data(2))
        mock_redraw.assert_not_called()


# ---------------------------------------------------------------------------
# _maybe_prefetch_history / _maybe_prefetch_future
# ---------------------------------------------------------------------------


class TestMaybePrefetch:
    def _screen_with_historical_zoom(self) -> CandleChartScreen:
        """Return a screen at a zoom level that supports historical intervals."""
        from stonks_cli.candles import HISTORICAL_INTERVALS

        screen = CandleChartScreen("AAPL")
        # Find a zoom level using a historical interval
        for idx, level in enumerate(_ZOOM_LEVELS):
            if level[2] in HISTORICAL_INTERVALS:
                screen._zoom_idx = idx
                break
        screen._data = _make_candle_data(5)
        screen._data_zoom_idx = screen._zoom_idx
        return screen

    def _screen_with_non_historical_zoom(self) -> CandleChartScreen:
        """Return a screen at a zoom level without historical interval support."""
        from stonks_cli.candles import HISTORICAL_INTERVALS

        screen = CandleChartScreen("AAPL")
        for idx, level in enumerate(_ZOOM_LEVELS):
            if level[2] not in HISTORICAL_INTERVALS:
                screen._zoom_idx = idx
                break
        screen._data = _make_candle_data(5)
        return screen

    def test_maybe_prefetch_history_non_historical_interval_skips(self):
        screen = self._screen_with_non_historical_zoom()
        with patch.object(screen, "_prefetch_history") as mock_pf:
            screen._maybe_prefetch_history()
        mock_pf.assert_not_called()

    def test_maybe_prefetch_history_already_prefetching_skips(self):
        screen = self._screen_with_historical_zoom()
        screen._prefetching = True
        with patch.object(screen, "_prefetch_history") as mock_pf:
            screen._maybe_prefetch_history()
        mock_pf.assert_not_called()

    def test_maybe_prefetch_history_starts_prefetch(self):
        screen = self._screen_with_historical_zoom()
        screen._prefetching = False
        with patch.object(screen, "_prefetch_history") as mock_pf:
            screen._maybe_prefetch_history()
        assert screen._prefetching is True
        mock_pf.assert_called_once()

    def test_maybe_prefetch_future_non_historical_interval_skips(self):
        screen = self._screen_with_non_historical_zoom()
        with patch.object(screen, "_prefetch_future") as mock_pf:
            screen._maybe_prefetch_future()
        mock_pf.assert_not_called()

    def test_maybe_prefetch_future_already_prefetching_skips(self):
        screen = self._screen_with_historical_zoom()
        screen._prefetching = True
        with patch.object(screen, "_prefetch_future") as mock_pf:
            screen._maybe_prefetch_future()
        mock_pf.assert_not_called()

    def test_maybe_prefetch_future_starts_prefetch(self):
        screen = self._screen_with_historical_zoom()
        screen._prefetching = False
        with patch.object(screen, "_prefetch_future") as mock_pf:
            screen._maybe_prefetch_future()
        assert screen._prefetching is True
        mock_pf.assert_called_once()

    @pytest.mark.parametrize("edge", ["history", "future"])
    def test_nothing_loaded_starts_no_prefetch(self, edge):
        screen = self._screen_with_historical_zoom()
        screen._data = CandleData()
        with patch.object(screen, f"_prefetch_{edge}") as mock_pf:
            getattr(screen, f"_maybe_prefetch_{edge}")()
        mock_pf.assert_not_called()
        assert screen._prefetching is False

    def test_prefetch_gets_its_window_from_the_ui_thread(self):
        screen = self._screen_with_historical_zoom()
        span = _ZOOM_LEVELS[screen._zoom_idx][3]
        with patch.object(screen, "_prefetch_history") as mock_pf:
            screen._maybe_prefetch_history()
        mock_pf.assert_called_once_with(
            screen._zoom_idx, *window_before(screen._data.dates[0], span)
        )

    @pytest.mark.parametrize("merge", ["_prepend_data", "_append_data"])
    def test_prefetch_from_a_left_zoom_level_is_dropped(self, merge):
        """Regression: candles prefetched before a zoom were merged into the
        new level's candles, mixing two intervals in one chart."""
        screen = self._screen_with_historical_zoom()
        screen._prefetching = True
        before = list(screen._data.dates)
        older_or_newer = CandleData(
            dates=["2025-01-01 09:30", "2025-12-01 09:30"],
            opens=[1.0, 1.0],
            highs=[1.0, 1.0],
            lows=[1.0, 1.0],
            closes=[1.0, 1.0],
            volumes=[1.0, 1.0],
        )
        with patch.object(screen, "_redraw"):
            getattr(screen, merge)(older_or_newer, screen._zoom_idx + 1)
        assert screen._data.dates == before
        assert screen._prefetching is False

    @pytest.mark.parametrize("edge", ["history", "future"])
    def test_no_prefetch_while_the_new_zoom_level_loads(self, edge):
        """Regression: pressing Home right after a zoom fetched the new
        level's candles next to the old level's, which were still shown."""
        screen = self._screen_with_historical_zoom()
        screen._data_zoom_idx = screen._zoom_idx - 1
        with patch.object(screen, f"_prefetch_{edge}") as mock_pf:
            getattr(screen, f"_maybe_prefetch_{edge}")()
        mock_pf.assert_not_called()
        assert screen._prefetching is False

    @pytest.mark.parametrize("merge", ["_prepend_data", "_append_data"])
    def test_prefetch_is_dropped_while_its_level_reloads(self, merge):
        """Zooming away and back before a prefetch returns leaves the other
        level's candles on screen until the reload lands."""
        screen = self._screen_with_historical_zoom()
        screen._data_zoom_idx = screen._zoom_idx + 1
        screen._prefetching = True
        before = list(screen._data.dates)
        older_or_newer = CandleData(
            dates=["2025-01-01 09:30", "2025-12-01 09:30"],
            opens=[1.0, 1.0],
            highs=[1.0, 1.0],
            lows=[1.0, 1.0],
            closes=[1.0, 1.0],
            volumes=[1.0, 1.0],
        )
        with patch.object(screen, "_redraw"):
            getattr(screen, merge)(older_or_newer, screen._zoom_idx)
        assert screen._data.dates == before
        assert screen._prefetching is False

    def test_loaded_candles_record_their_zoom_level(self):
        screen = self._screen_with_historical_zoom()
        screen._data_zoom_idx = -1
        with patch.object(screen, "_redraw"):
            screen._apply_data(_make_candle_data(3), zoom_idx=screen._zoom_idx)
        assert screen._shows(screen._zoom_idx)


# ---------------------------------------------------------------------------
# CandleChartScreen TUI tests (compose, on_resize, _apply_bid_ask, _redraw)
# ---------------------------------------------------------------------------


def _make_app_for_chart() -> PortfolioApp:
    from stonks_cli.models import Portfolio, Position

    portfolio = Portfolio(positions=[Position("AAPL", 10, 150.0)])
    return make_app(
        portfolios=[portfolio],
        prices={"AAPL": 160.0},
        forex_rates={"USD": {"USD": 1.0}},
    )


@pytest.mark.asyncio
async def test_candle_chart_screen_compose():
    """CandleChartScreen composes its expected widgets."""
    from textual.widgets import Label

    app = _make_app_for_chart()

    async with app.run_test() as pilot:
        screen = CandleChartScreen("AAPL")
        with (
            patch.object(CandleChartScreen, "_load_data"),
            patch.object(CandleChartScreen, "_restart_timer"),
            patch.object(CandleChartScreen, "_refresh_bid_ask"),
        ):
            app.push_screen(screen)
            await pilot.pause()

        assert screen.query_one("#chart-title", Label) is not None
        assert screen.query_one("#ohlc-bar") is not None
        assert screen.query_one("#candle-chart") is not None
        assert screen.query_one("#zoom-label") is not None


@pytest.mark.asyncio
async def test_candle_chart_apply_bid_ask():
    """_apply_bid_ask updates _data bid/ask and triggers redraw."""
    app = _make_app_for_chart()

    async with app.run_test() as pilot:
        screen = CandleChartScreen("AAPL")
        with (
            patch.object(CandleChartScreen, "_load_data"),
            patch.object(CandleChartScreen, "_restart_timer"),
            patch.object(CandleChartScreen, "_refresh_bid_ask"),
        ):
            app.push_screen(screen)
            await pilot.pause()

        with patch.object(screen, "_redraw") as mock_redraw:
            screen._apply_bid_ask(101.5, 102.5)

        assert screen._data.bid == 101.5
        assert screen._data.ask == 102.5
        mock_redraw.assert_called_once()


@pytest.mark.asyncio
async def test_candle_chart_redraw_with_data():
    """_redraw runs without error when data is populated."""
    app = _make_app_for_chart()

    async with app.run_test() as pilot:
        screen = CandleChartScreen("AAPL")
        with (
            patch.object(CandleChartScreen, "_load_data"),
            patch.object(CandleChartScreen, "_restart_timer"),
            patch.object(CandleChartScreen, "_refresh_bid_ask"),
        ):
            app.push_screen(screen)
            await pilot.pause()

        # Populate data and call _redraw
        screen._data = _make_candle_data(5)
        screen._data.bid = 101.0
        screen._data.ask = 102.0
        screen._data.last = 101.5
        screen._redraw()
        await pilot.pause()

        from textual.widgets import Static

        ohlc = screen.query_one("#ohlc-bar", Static)
        assert "O:" in str(ohlc.content)


@pytest.mark.asyncio
async def test_candle_chart_redraw_empty_data_no_crash():
    """_redraw does nothing when data is empty."""
    app = _make_app_for_chart()

    async with app.run_test() as pilot:
        screen = CandleChartScreen("AAPL")
        with (
            patch.object(CandleChartScreen, "_load_data"),
            patch.object(CandleChartScreen, "_restart_timer"),
            patch.object(CandleChartScreen, "_refresh_bid_ask"),
        ):
            app.push_screen(screen)
            await pilot.pause()

        # Should not raise
        screen._redraw()


@pytest.mark.asyncio
async def test_candle_chart_on_resize():
    """on_resize triggers _redraw."""
    app = _make_app_for_chart()

    async with app.run_test() as pilot:
        screen = CandleChartScreen("AAPL")
        with (
            patch.object(CandleChartScreen, "_load_data"),
            patch.object(CandleChartScreen, "_restart_timer"),
            patch.object(CandleChartScreen, "_refresh_bid_ask"),
        ):
            app.push_screen(screen)
            await pilot.pause()

        with patch.object(screen, "_redraw") as mock_redraw:
            screen.on_resize()

        mock_redraw.assert_called_once()


@pytest.mark.asyncio
async def test_candle_chart_cursor_left_at_end_triggers_prefetch():
    """cursor_left at position 0 triggers _maybe_prefetch_history."""
    app = _make_app_for_chart()

    async with app.run_test() as pilot:
        screen = CandleChartScreen("AAPL")
        with (
            patch.object(CandleChartScreen, "_load_data"),
            patch.object(CandleChartScreen, "_restart_timer"),
            patch.object(CandleChartScreen, "_refresh_bid_ask"),
        ):
            app.push_screen(screen)
            await pilot.pause()

        screen._data = _make_candle_data(5)
        screen._cursor = 0  # already at leftmost

        with (
            patch.object(screen, "_maybe_prefetch_history") as mock_pf,
            patch.object(screen, "_redraw"),
        ):
            screen.action_cursor_left()

        mock_pf.assert_called_once()


@pytest.mark.asyncio
async def test_candle_chart_cursor_right_at_end_triggers_prefetch():
    """cursor_right at last position triggers _maybe_prefetch_future."""
    app = _make_app_for_chart()

    async with app.run_test() as pilot:
        screen = CandleChartScreen("AAPL")
        with (
            patch.object(CandleChartScreen, "_load_data"),
            patch.object(CandleChartScreen, "_restart_timer"),
            patch.object(CandleChartScreen, "_refresh_bid_ask"),
        ):
            app.push_screen(screen)
            await pilot.pause()

        screen._data = _make_candle_data(5)
        screen._cursor = 4  # already at rightmost

        with (
            patch.object(screen, "_maybe_prefetch_future") as mock_pf,
            patch.object(screen, "_redraw"),
        ):
            screen.action_cursor_right()

        mock_pf.assert_called_once()


@pytest.mark.asyncio
async def test_candle_chart_cursor_home_triggers_prefetch():
    """action_cursor_home triggers _maybe_prefetch_history."""
    app = _make_app_for_chart()

    async with app.run_test() as pilot:
        screen = CandleChartScreen("AAPL")
        with (
            patch.object(CandleChartScreen, "_load_data"),
            patch.object(CandleChartScreen, "_restart_timer"),
            patch.object(CandleChartScreen, "_refresh_bid_ask"),
        ):
            app.push_screen(screen)
            await pilot.pause()

        screen._data = _make_candle_data(5)
        screen._cursor = 4

        with (
            patch.object(screen, "_maybe_prefetch_history") as mock_pf,
            patch.object(screen, "_redraw"),
        ):
            screen.action_cursor_home()

        assert screen._cursor == 0
        mock_pf.assert_called_once()


@pytest.mark.asyncio
async def test_candle_chart_cursor_end_triggers_prefetch():
    """action_cursor_end triggers _maybe_prefetch_future."""
    app = _make_app_for_chart()

    async with app.run_test() as pilot:
        screen = CandleChartScreen("AAPL")
        with (
            patch.object(CandleChartScreen, "_load_data"),
            patch.object(CandleChartScreen, "_restart_timer"),
            patch.object(CandleChartScreen, "_refresh_bid_ask"),
        ):
            app.push_screen(screen)
            await pilot.pause()

        screen._data = _make_candle_data(5)
        screen._cursor = 2

        with (
            patch.object(screen, "_maybe_prefetch_future") as mock_pf,
            patch.object(screen, "_redraw"),
        ):
            screen.action_cursor_end()

        assert screen._cursor == -1
        mock_pf.assert_called_once()


@pytest.mark.asyncio
async def test_candle_chart_cursor_left_when_empty():
    """cursor_left on empty data does nothing."""
    app = _make_app_for_chart()

    async with app.run_test() as pilot:
        screen = CandleChartScreen("AAPL")
        with (
            patch.object(CandleChartScreen, "_load_data"),
            patch.object(CandleChartScreen, "_restart_timer"),
            patch.object(CandleChartScreen, "_refresh_bid_ask"),
        ):
            app.push_screen(screen)
            await pilot.pause()

        # data is empty
        with patch.object(screen, "_redraw") as mock_redraw:
            screen.action_cursor_left()
        mock_redraw.assert_not_called()


@pytest.mark.asyncio
async def test_candle_chart_worker_thread_load_data_success():
    """_load_data worker calls _apply_data on success."""
    app = _make_app_for_chart()
    result_data = _make_candle_data(5)

    async with app.run_test() as pilot:
        screen = CandleChartScreen("AAPL")
        with (
            patch.object(CandleChartScreen, "_load_data"),
            patch.object(CandleChartScreen, "_restart_timer"),
            patch.object(CandleChartScreen, "_refresh_bid_ask"),
        ):
            app.push_screen(screen)
            await pilot.pause()

        with patch("stonks_cli.chart.fetch_candles", return_value=result_data):
            with patch.object(screen, "_call_from_thread_if_running") as mock_call:
                CandleChartScreen._fetch_worker.__wrapped__(
                    screen, screen._zoom_idx, None
                )
                assert mock_call.called
                args = mock_call.call_args_list[0]
                assert args[0][0] == screen._apply_data


@pytest.mark.asyncio
async def test_candle_chart_worker_thread_load_data_error():
    """_load_data worker returns early on exception without calling _apply_data."""
    app = _make_app_for_chart()

    async with app.run_test() as pilot:
        screen = CandleChartScreen("AAPL")
        with (
            patch.object(CandleChartScreen, "_load_data"),
            patch.object(CandleChartScreen, "_restart_timer"),
            patch.object(CandleChartScreen, "_refresh_bid_ask"),
        ):
            app.push_screen(screen)
            await pilot.pause()

        err = RuntimeError("network")
        with patch("stonks_cli.chart.fetch_candles", side_effect=err):
            with patch.object(screen, "_call_from_thread_if_running") as mock_call:
                CandleChartScreen._fetch_worker.__wrapped__(
                    screen, screen._zoom_idx, None
                )
                mock_call.assert_not_called()


# ---------------------------------------------------------------------------
# _restart_timer -- needs mounted screen (set_interval available)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_restart_timer_runs_after_mount():
    """_restart_timer sets up a periodic timer without raising."""
    app = _make_app_for_chart()

    async with app.run_test() as pilot:
        screen = CandleChartScreen("AAPL")
        with (
            patch.object(CandleChartScreen, "_load_data"),
            patch.object(CandleChartScreen, "_refresh_bid_ask"),
        ):
            # Don't patch _restart_timer so it actually runs
            app.push_screen(screen)
            await pilot.pause()

        assert screen._refresh_timer is not None


@pytest.mark.asyncio
async def test_restart_timer_stops_existing_timer():
    """_restart_timer cancels an existing timer before creating a new one."""
    app = _make_app_for_chart()

    async with app.run_test() as pilot:
        screen = CandleChartScreen("AAPL")
        with (
            patch.object(CandleChartScreen, "_load_data"),
            patch.object(CandleChartScreen, "_refresh_bid_ask"),
        ):
            app.push_screen(screen)
            await pilot.pause()

        first_timer = screen._refresh_timer
        screen._restart_timer()
        await pilot.pause()
        assert screen._refresh_timer is not first_timer


# ---------------------------------------------------------------------------
# _redraw with y_scale != 1.0
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_redraw_with_y_scale_active():
    """_redraw executes the y_scale != 1.0 branch without error."""
    app = _make_app_for_chart()

    async with app.run_test() as pilot:
        screen = CandleChartScreen("AAPL")
        with (
            patch.object(CandleChartScreen, "_load_data"),
            patch.object(CandleChartScreen, "_restart_timer"),
            patch.object(CandleChartScreen, "_refresh_bid_ask"),
        ):
            app.push_screen(screen)
            await pilot.pause()

        screen._data = _make_candle_data(10)
        screen._y_scale = 2.0  # triggers y_scale != 1.0 branch
        screen._redraw()
        await pilot.pause()

        from textual.widgets import Static

        ohlc = screen.query_one("#ohlc-bar", Static)
        assert "O:" in str(ohlc.content)


# ---------------------------------------------------------------------------
# _prefetch_history and _prefetch_future full worker paths (with data)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_prefetch_history_worker_with_data():
    """_prefetch_history worker calls _prepend_data when fetch succeeds."""
    from stonks_cli.candles import HISTORICAL_INTERVALS

    app = _make_app_for_chart()

    async with app.run_test() as pilot:
        screen = CandleChartScreen("AAPL")
        with (
            patch.object(CandleChartScreen, "_load_data"),
            patch.object(CandleChartScreen, "_restart_timer"),
            patch.object(CandleChartScreen, "_refresh_bid_ask"),
        ):
            for idx, level in enumerate(_ZOOM_LEVELS):
                if level[2] in HISTORICAL_INTERVALS:
                    screen._zoom_idx = idx
                    break
            app.push_screen(screen)
            await pilot.pause()

        screen._data = _make_candle_data(5)
        older = _make_candle_data(3)
        older.dates = [f"2025-02-{i + 1:02d} 09:30" for i in range(3)]

        calls = []

        def record_call(fn, *args):
            calls.append((fn, args))

        cftir = "_call_from_thread_if_running"
        with patch("stonks_cli.chart.fetch_candles", return_value=older):
            with patch.object(screen, cftir, side_effect=record_call):
                CandleChartScreen._prefetch_history.__wrapped__(
                    screen, screen._zoom_idx, "2025-02-01", "2025-03-01"
                )

        assert any(fn == screen._prepend_data for fn, _ in calls)


@pytest.mark.asyncio
async def test_prefetch_history_worker_fetch_error():
    """_prefetch_history worker resets _prefetching on exception."""
    from stonks_cli.candles import HISTORICAL_INTERVALS

    app = _make_app_for_chart()

    async with app.run_test() as pilot:
        screen = CandleChartScreen("AAPL")
        with (
            patch.object(CandleChartScreen, "_load_data"),
            patch.object(CandleChartScreen, "_restart_timer"),
            patch.object(CandleChartScreen, "_refresh_bid_ask"),
        ):
            for idx, level in enumerate(_ZOOM_LEVELS):
                if level[2] in HISTORICAL_INTERVALS:
                    screen._zoom_idx = idx
                    break
            app.push_screen(screen)
            await pilot.pause()

        screen._data = _make_candle_data(5)
        screen._prefetching = True

        calls = []

        def record_call(fn, *args):
            calls.append((fn, args))

        cftir = "_call_from_thread_if_running"
        err = RuntimeError("error")
        with patch("stonks_cli.chart.fetch_candles", side_effect=err):
            with patch.object(screen, cftir, side_effect=record_call):
                CandleChartScreen._prefetch_history.__wrapped__(
                    screen, screen._zoom_idx, "2025-02-01", "2025-03-01"
                )

        assert any(fn == screen._prefetch_failed for fn, _ in calls)


@pytest.mark.asyncio
async def test_prefetch_future_worker_with_data():
    """_prefetch_future worker calls _append_data when fetch succeeds."""
    from stonks_cli.candles import HISTORICAL_INTERVALS

    app = _make_app_for_chart()

    async with app.run_test() as pilot:
        screen = CandleChartScreen("AAPL")
        with (
            patch.object(CandleChartScreen, "_load_data"),
            patch.object(CandleChartScreen, "_restart_timer"),
            patch.object(CandleChartScreen, "_refresh_bid_ask"),
        ):
            for idx, level in enumerate(_ZOOM_LEVELS):
                if level[2] in HISTORICAL_INTERVALS:
                    screen._zoom_idx = idx
                    break
            app.push_screen(screen)
            await pilot.pause()

        screen._data = _make_candle_data(5)
        newer = CandleData(
            dates=["2025-03-20 09:30", "2025-03-21 09:30"],
            opens=[110.0, 111.0],
            highs=[115.0, 116.0],
            lows=[108.0, 109.0],
            closes=[112.0, 113.0],
            volumes=[1500.0, 1600.0],
        )

        calls = []

        def record_call(fn, *args):
            calls.append((fn, args))

        cftir = "_call_from_thread_if_running"
        with patch("stonks_cli.chart.fetch_candles", return_value=newer):
            with patch.object(screen, cftir, side_effect=record_call):
                CandleChartScreen._prefetch_future.__wrapped__(
                    screen, screen._zoom_idx, "2025-03-01", "2025-04-01"
                )

        assert any(fn == screen._append_data for fn, _ in calls)


@pytest.mark.asyncio
async def test_prefetch_future_worker_fetch_error():
    """_prefetch_future worker resets _prefetching on exception."""
    from stonks_cli.candles import HISTORICAL_INTERVALS

    app = _make_app_for_chart()

    async with app.run_test() as pilot:
        screen = CandleChartScreen("AAPL")
        with (
            patch.object(CandleChartScreen, "_load_data"),
            patch.object(CandleChartScreen, "_restart_timer"),
            patch.object(CandleChartScreen, "_refresh_bid_ask"),
        ):
            for idx, level in enumerate(_ZOOM_LEVELS):
                if level[2] in HISTORICAL_INTERVALS:
                    screen._zoom_idx = idx
                    break
            app.push_screen(screen)
            await pilot.pause()

        screen._data = _make_candle_data(5)
        screen._prefetching = True

        calls = []

        def record_call(fn, *args):
            calls.append((fn, args))

        cftir = "_call_from_thread_if_running"
        err = RuntimeError("error")
        with patch("stonks_cli.chart.fetch_candles", side_effect=err):
            with patch.object(screen, cftir, side_effect=record_call):
                CandleChartScreen._prefetch_future.__wrapped__(
                    screen, screen._zoom_idx, "2025-03-01", "2025-04-01"
                )

        assert any(fn == screen._prefetch_failed for fn, _ in calls)


# ---------------------------------------------------------------------------
# Cursor actions that reach position boundary (trigger prefetch)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_cursor_left_reaches_zero_triggers_prefetch():
    """Moving cursor left to position 0 triggers _maybe_prefetch_history."""
    app = _make_app_for_chart()

    async with app.run_test() as pilot:
        screen = CandleChartScreen("AAPL")
        with (
            patch.object(CandleChartScreen, "_load_data"),
            patch.object(CandleChartScreen, "_restart_timer"),
            patch.object(CandleChartScreen, "_refresh_bid_ask"),
        ):
            app.push_screen(screen)
            await pilot.pause()

        screen._data = _make_candle_data(5)
        screen._cursor = 1  # one step from 0

        with (
            patch.object(screen, "_maybe_prefetch_history") as mock_pf,
            patch.object(screen, "_redraw"),
        ):
            screen.action_cursor_left()

        assert screen._cursor == 0
        mock_pf.assert_called_once()


@pytest.mark.asyncio
async def test_cursor_right_reaches_last_triggers_prefetch():
    """Moving cursor right to last position triggers _maybe_prefetch_future."""
    app = _make_app_for_chart()

    async with app.run_test() as pilot:
        screen = CandleChartScreen("AAPL")
        with (
            patch.object(CandleChartScreen, "_load_data"),
            patch.object(CandleChartScreen, "_restart_timer"),
            patch.object(CandleChartScreen, "_refresh_bid_ask"),
        ):
            app.push_screen(screen)
            await pilot.pause()

        screen._data = _make_candle_data(5)
        screen._cursor = 3  # one step from last (index 4)

        with (
            patch.object(screen, "_maybe_prefetch_future") as mock_pf,
            patch.object(screen, "_redraw"),
        ):
            screen.action_cursor_right()

        assert screen._cursor == 4
        mock_pf.assert_called_once()


@pytest.mark.asyncio
async def test_cursor_right_when_empty():
    """cursor_right on empty data does nothing."""
    app = _make_app_for_chart()

    async with app.run_test() as pilot:
        screen = CandleChartScreen("AAPL")
        with (
            patch.object(CandleChartScreen, "_load_data"),
            patch.object(CandleChartScreen, "_restart_timer"),
            patch.object(CandleChartScreen, "_refresh_bid_ask"),
        ):
            app.push_screen(screen)
            await pilot.pause()

        with patch.object(screen, "_redraw") as mock_redraw:
            screen.action_cursor_right()
        mock_redraw.assert_not_called()


@pytest.mark.asyncio
async def test_cursor_home_when_empty():
    """cursor_home on empty data does nothing."""
    app = _make_app_for_chart()

    async with app.run_test() as pilot:
        screen = CandleChartScreen("AAPL")
        with (
            patch.object(CandleChartScreen, "_load_data"),
            patch.object(CandleChartScreen, "_restart_timer"),
            patch.object(CandleChartScreen, "_refresh_bid_ask"),
        ):
            app.push_screen(screen)
            await pilot.pause()

        with patch.object(screen, "_redraw") as mock_redraw:
            screen.action_cursor_home()
        mock_redraw.assert_not_called()


@pytest.mark.asyncio
async def test_cursor_end_when_empty():
    """cursor_end on empty data does nothing."""
    app = _make_app_for_chart()

    async with app.run_test() as pilot:
        screen = CandleChartScreen("AAPL")
        with (
            patch.object(CandleChartScreen, "_load_data"),
            patch.object(CandleChartScreen, "_restart_timer"),
            patch.object(CandleChartScreen, "_refresh_bid_ask"),
        ):
            app.push_screen(screen)
            await pilot.pause()

        with patch.object(screen, "_redraw") as mock_redraw:
            screen.action_cursor_end()
        mock_redraw.assert_not_called()
