"""Tests for stonks_cli.candles: merging and slicing candles.

Fetching is covered in tests/test_chart.py with the screen that uses it.
"""

from stonks_cli.candles import (
    CandleData,
    centred_window,
    window_after,
    window_before,
)


def _candles(*days: int) -> CandleData:
    return CandleData(
        dates=[f"2025-03-{d:02d} 09:30" for d in days],
        opens=[float(d) for d in days],
        highs=[float(d) + 1 for d in days],
        lows=[float(d) - 1 for d in days],
        closes=[float(d) for d in days],
        volumes=[100.0] * len(days),
        last=float(days[-1]) if days else None,
    )


def test_window_slices_every_field_and_drops_quotes():
    view = _candles(1, 2, 3, 4).window(1, 3)
    assert view.dates == ["2025-03-02 09:30", "2025-03-03 09:30"]
    assert view.closes == [2.0, 3.0]
    assert view.volumes == [100.0, 100.0]
    assert view.last is None


def test_prepend_older_skips_overlap():
    data = _candles(3, 4)
    assert data.prepend_older(_candles(1, 2, 3)) == 2
    assert data.closes == [1.0, 2.0, 3.0, 4.0]


def test_append_newer_skips_overlap():
    data = _candles(1, 2)
    assert data.append_newer(_candles(2, 3)) == 1
    assert data.closes == [1.0, 2.0, 3.0]


def test_merging_into_nothing_keeps_nothing():
    data = CandleData()
    assert data.prepend_older(_candles(1)) == 0
    assert data.append_newer(_candles(1)) == 0
    assert len(data) == 0


def test_centred_window_spans_the_target_day():
    assert centred_window("2025-03-15 09:30", 10) == ("2025-03-10", "2025-03-21")


def test_window_before_ends_on_the_first_day():
    # Yahoo's end is exclusive: the first day's candles are not fetched again.
    assert window_before("2025-03-15 09:30", 30) == ("2025-02-13", "2025-03-15")


def test_window_after_starts_on_the_last_day():
    assert window_after("2025-03-15 15:55", 5) == ("2025-03-15", "2025-03-20")
