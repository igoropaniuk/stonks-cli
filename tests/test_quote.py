"""Tests for the value filters in stonks_cli.quote."""

import pytest

from stonks_cli.quote import finite, valid_price


class TestFinite:
    @pytest.mark.parametrize(
        "value", [None, "not_a_number", float("inf"), float("-inf"), float("nan")]
    )
    def test_unusable_values_are_none(self, value):
        assert finite(value) is None

    @pytest.mark.parametrize(
        ("value", "expected"), [(42.5, 42.5), (0.0, 0.0), ("3", 3.0)]
    )
    def test_numbers_are_floats(self, value, expected):
        assert finite(value) == pytest.approx(expected)


class TestValidPrice:
    @pytest.mark.parametrize("value", [None, 0.0, -1.0, float("nan"), float("inf")])
    def test_unusable_prices_are_none(self, value):
        assert valid_price(value) is None

    def test_positive_price_kept(self):
        assert valid_price(12.5) == pytest.approx(12.5)
