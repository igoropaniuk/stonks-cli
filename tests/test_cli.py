"""Tests for stonks_cli.main CLI commands."""

import json
from pathlib import Path
from unittest.mock import patch

import pytest
from click.testing import CliRunner

from stonks_cli import __version__
from stonks_cli.main import main
from stonks_cli.models import CashPosition, Portfolio, Position
from stonks_cli.show import format_show_table
from stonks_cli.storage import PORTFOLIO_CONFIG_DIR, PortfolioStore
from tests.helpers import snapshot_from_maps


@pytest.fixture
def runner() -> CliRunner:
    return CliRunner()


@pytest.fixture
def portfolio_file(tmp_path: Path) -> Path:
    return tmp_path / "portfolio.yaml"


def invoke(runner: CliRunner, portfolio_file: Path, *args: str):
    return runner.invoke(main, ["--portfolio", str(portfolio_file), *args])


# ---------------------------------------------------------------------------
# add
# ---------------------------------------------------------------------------


class TestAdd:
    def test_adds_new_position(self, runner, portfolio_file):
        result = invoke(runner, portfolio_file, "add", "AAPL", "100", "150.0")
        assert result.exit_code == 0
        assert "AAPL" in result.output

        portfolio = PortfolioStore(path=portfolio_file).load()
        pos = portfolio.get_position("AAPL")
        assert pos is not None
        assert pos.quantity == 100
        assert pos.avg_cost == pytest.approx(150.0)

    def test_add_normalises_symbol_to_uppercase(self, runner, portfolio_file):
        result = invoke(runner, portfolio_file, "add", "aapl", "10", "150.0")
        assert result.exit_code == 0
        portfolio = PortfolioStore(path=portfolio_file).load()
        assert portfolio.get_position("AAPL") is not None

    def test_add_twice_averages_cost(self, runner, portfolio_file):
        invoke(runner, portfolio_file, "add", "AAPL", "100", "100.0")
        invoke(runner, portfolio_file, "add", "AAPL", "100", "200.0")

        portfolio = PortfolioStore(path=portfolio_file).load()
        pos = portfolio.get_position("AAPL")
        assert pos is not None
        assert pos.quantity == 200
        assert pos.avg_cost == pytest.approx(150.0)

    def test_output_shows_updated_position(self, runner, portfolio_file):
        invoke(runner, portfolio_file, "add", "AAPL", "100", "100.0")
        result = invoke(runner, portfolio_file, "add", "AAPL", "100", "200.0")
        assert "200 shares" in result.output
        assert "150.00" in result.output  # new avg cost

    def test_creates_portfolio_file_if_missing(self, runner, portfolio_file):
        assert not portfolio_file.exists()
        invoke(runner, portfolio_file, "add", "AAPL", "10", "150.0")
        assert portfolio_file.exists()

    def test_fractional_quantity_accepted(self, runner, portfolio_file):
        result = invoke(runner, portfolio_file, "add", "BTC-USD", "0.5", "60000")
        assert result.exit_code == 0, result.output
        pos = PortfolioStore(path=portfolio_file).load().get_position("BTC-USD")
        assert pos is not None
        assert pos.quantity == pytest.approx(0.5)

    @pytest.mark.parametrize("args", [["AAPL", "0", "150"], ["AAPL", "1", "0"]])
    def test_non_positive_values_rejected(self, runner, portfolio_file, args):
        result = invoke(runner, portfolio_file, "add", *args)
        assert result.exit_code != 0
        assert "positive" in result.output
        assert not portfolio_file.exists()

    def test_crypto_symbol_is_tagged(self, runner, portfolio_file):
        """README promises BTC-USD is priced via CoinGecko: that needs
        asset_type=crypto.  BTC is an ambiguous ticker (many coins use it),
        so it is not in the bundled map and the ID is resolved by CoinGecko
        search at refresh time; external_id stays unset here."""
        result = invoke(runner, portfolio_file, "add", "btc-usd", "0.5", "60000")
        assert result.exit_code == 0, result.output
        assert "crypto" in result.output
        pos = PortfolioStore(path=portfolio_file).load().get_position("BTC-USD")
        assert pos.asset_type == "crypto"
        assert pos.external_id is None

    def test_unambiguous_crypto_gets_coin_id_from_bundled_map(
        self, runner, portfolio_file
    ):
        import importlib.resources
        import json

        mapping = json.loads(
            importlib.resources.files("stonks_cli.data")
            .joinpath("coingecko_coins.json")
            .read_text(encoding="utf-8")
        )
        sym, cg_id = next(
            (k, v) for k, v in sorted(mapping.items()) if k.isalpha() and len(k) > 2
        )
        result = invoke(runner, portfolio_file, "add", f"{sym}-USD", "1", "1")
        assert result.exit_code == 0, result.output
        pos = PortfolioStore(path=portfolio_file).load().get_position(f"{sym}-USD")
        assert pos.asset_type == "crypto"
        assert pos.external_id == cg_id

    def test_share_class_is_not_tagged_crypto(self, runner, portfolio_file):
        invoke(runner, portfolio_file, "add", "BRK-B", "1", "400")
        pos = PortfolioStore(path=portfolio_file).load().get_position("BRK-B")
        assert pos.asset_type is None
        assert pos.external_id is None

    def test_explicit_options_win(self, runner, portfolio_file):
        result = invoke(
            runner,
            portfolio_file,
            "add",
            "ASML.AS",
            "2",
            "680",
            "--currency",
            "eur",
            "--asset-type",
            "etf",
            "--external-id",
            "x",
        )
        assert result.exit_code == 0, result.output
        pos = PortfolioStore(path=portfolio_file).load().get_position("ASML.AS")
        assert (pos.currency, pos.asset_type, pos.external_id) == ("EUR", "etf", "x")

    def test_top_up_keeps_existing_metadata(self, runner, portfolio_file):
        invoke(
            runner, portfolio_file, "add", "ASML.AS", "2", "680", "--currency", "EUR"
        )
        invoke(
            runner, portfolio_file, "add", "ASML.AS", "1", "700", "--currency", "USD"
        )
        pos = PortfolioStore(path=portfolio_file).load().get_position("ASML.AS")
        assert pos.currency == "EUR"
        assert pos.quantity == 3


# ---------------------------------------------------------------------------
# remove
# ---------------------------------------------------------------------------


class TestRemove:
    def test_removes_full_position(self, runner, portfolio_file):
        invoke(runner, portfolio_file, "add", "AAPL", "100", "150.0")
        result = invoke(runner, portfolio_file, "remove", "AAPL", "100")
        assert result.exit_code == 0

        portfolio = PortfolioStore(path=portfolio_file).load()
        assert portfolio.get_position("AAPL") is None

    def test_removes_partial_position(self, runner, portfolio_file):
        invoke(runner, portfolio_file, "add", "AAPL", "100", "150.0")
        invoke(runner, portfolio_file, "remove", "AAPL", "40")

        portfolio = PortfolioStore(path=portfolio_file).load()
        pos = portfolio.get_position("AAPL")
        assert pos is not None
        assert pos.quantity == 60

    def test_removes_fractional_quantity(self, runner, portfolio_file):
        invoke(runner, portfolio_file, "add", "BTC-USD", "0.5", "60000")
        result = invoke(runner, portfolio_file, "remove", "BTC-USD", "0.25")
        assert result.exit_code == 0, result.output
        pos = PortfolioStore(path=portfolio_file).load().get_position("BTC-USD")
        assert pos.quantity == pytest.approx(0.25)

    def test_error_on_unknown_symbol(self, runner, portfolio_file):
        result = invoke(runner, portfolio_file, "remove", "MSFT", "10")
        assert result.exit_code != 0
        assert "MSFT" in result.output

    def test_error_on_excess_quantity(self, runner, portfolio_file):
        invoke(runner, portfolio_file, "add", "AAPL", "50", "150.0")
        result = invoke(runner, portfolio_file, "remove", "AAPL", "100")
        assert result.exit_code != 0
        assert "50 held" in result.output


# ---------------------------------------------------------------------------
# dashboard
# ---------------------------------------------------------------------------


class TestDashboard:
    @patch("stonks_cli.main.PortfolioApp")
    def test_empty_portfolio_launches_app(self, mock_app_cls, runner, portfolio_file):
        result = invoke(runner, portfolio_file, "dashboard")
        assert result.exit_code == 0
        mock_app_cls.assert_called_once()
        mock_app_cls.return_value.run.assert_called_once()

    @patch("stonks_cli.main.PortfolioApp")
    def test_dashboard_launches_app(self, mock_app_cls, runner, portfolio_file):
        invoke(runner, portfolio_file, "add", "AAPL", "100", "150.0")

        result = invoke(runner, portfolio_file, "dashboard")

        assert result.exit_code == 0
        mock_app_cls.assert_called_once()
        mock_app_cls.return_value.run.assert_called_once()

    @patch("stonks_cli.main.PortfolioApp")
    def test_dashboard_passes_portfolio_to_app(
        self, mock_app_cls, runner, portfolio_file
    ):
        invoke(runner, portfolio_file, "add", "AAPL", "100", "150.0")
        invoke(runner, portfolio_file, "add", "NVDA", "10", "800.0")

        invoke(runner, portfolio_file, "dashboard")

        _, kwargs = mock_app_cls.call_args
        symbols = [p.symbol for p in kwargs["portfolios"][0].positions]
        assert "AAPL" in symbols
        assert "NVDA" in symbols

    @patch("stonks_cli.main.PortfolioApp")
    def test_dashboard_starts_with_empty_prices(
        self, mock_app_cls, runner, portfolio_file
    ):
        invoke(runner, portfolio_file, "add", "AAPL", "100", "150.0")

        invoke(runner, portfolio_file, "dashboard")

        _, kwargs = mock_app_cls.call_args
        assert kwargs.get("snapshot") is None
        assert len(kwargs["portfolios"]) == 1

    @patch("stonks_cli.main.PortfolioApp")
    def test_dashboard_default_refresh_interval(
        self, mock_app_cls, runner, portfolio_file
    ):
        invoke(runner, portfolio_file, "add", "AAPL", "100", "150.0")

        invoke(runner, portfolio_file, "dashboard")

        _, kwargs = mock_app_cls.call_args
        assert kwargs["refresh_interval"] == 60.0

    @patch("stonks_cli.main.PortfolioApp")
    def test_dashboard_custom_refresh_interval(
        self, mock_app_cls, runner, portfolio_file
    ):
        invoke(runner, portfolio_file, "add", "AAPL", "100", "150.0")

        invoke(runner, portfolio_file, "dashboard", "--refresh", "10")

        _, kwargs = mock_app_cls.call_args
        assert kwargs["refresh_interval"] == 10.0

    @patch("stonks_cli.main.PortfolioApp")
    def test_dashboard_read_only(self, mock_app_cls, runner, portfolio_file):
        invoke(runner, portfolio_file, "dashboard")
        assert mock_app_cls.call_args.kwargs["read_only"] is False

        invoke(runner, portfolio_file, "dashboard", "--read-only")
        assert mock_app_cls.call_args.kwargs["read_only"] is True

    @patch("stonks_cli.main.PortfolioApp")
    def test_dashboard_shows_with_only_cash(self, mock_app_cls, runner, portfolio_file):
        invoke(runner, portfolio_file, "add-cash", "USD", "5000")

        result = invoke(runner, portfolio_file, "dashboard")

        assert result.exit_code == 0
        mock_app_cls.assert_called_once()


# ---------------------------------------------------------------------------
# add-cash
# ---------------------------------------------------------------------------


class TestAddCash:
    def test_adds_new_cash_position(self, runner, portfolio_file):
        result = invoke(runner, portfolio_file, "add-cash", "USD", "5000")
        assert result.exit_code == 0
        assert "USD" in result.output

        portfolio = PortfolioStore(path=portfolio_file).load()
        cash = portfolio.get_cash("USD")
        assert cash is not None
        assert cash.amount == pytest.approx(5000.0)

    def test_add_cash_normalises_currency(self, runner, portfolio_file):
        invoke(runner, portfolio_file, "add-cash", "eur", "1000")
        portfolio = PortfolioStore(path=portfolio_file).load()
        assert portfolio.get_cash("EUR") is not None

    def test_add_cash_twice_accumulates(self, runner, portfolio_file):
        invoke(runner, portfolio_file, "add-cash", "USD", "3000")
        invoke(runner, portfolio_file, "add-cash", "USD", "2000")
        portfolio = PortfolioStore(path=portfolio_file).load()
        assert portfolio.get_cash("USD").amount == pytest.approx(5000.0)


# ---------------------------------------------------------------------------
# remove-cash
# ---------------------------------------------------------------------------


class TestRemoveCash:
    def test_removes_full_cash_position(self, runner, portfolio_file):
        invoke(runner, portfolio_file, "add-cash", "USD", "1000")
        result = invoke(runner, portfolio_file, "remove-cash", "USD", "1000")
        assert result.exit_code == 0
        portfolio = PortfolioStore(path=portfolio_file).load()
        assert portfolio.get_cash("USD") is None

    def test_removes_partial_cash(self, runner, portfolio_file):
        invoke(runner, portfolio_file, "add-cash", "EUR", "2000")
        invoke(runner, portfolio_file, "remove-cash", "EUR", "500")
        portfolio = PortfolioStore(path=portfolio_file).load()
        assert portfolio.get_cash("EUR").amount == pytest.approx(1500.0)

    def test_error_on_missing_currency(self, runner, portfolio_file):
        result = invoke(runner, portfolio_file, "remove-cash", "USD", "100")
        assert result.exit_code != 0

    def test_error_on_excess_amount(self, runner, portfolio_file):
        invoke(runner, portfolio_file, "add-cash", "USD", "500")
        result = invoke(runner, portfolio_file, "remove-cash", "USD", "1000")
        assert result.exit_code != 0
        assert "only 500.00 held" in result.output


# ---------------------------------------------------------------------------
# portfolio name resolution
# ---------------------------------------------------------------------------


class TestResolvePortfolioPath:
    def test_none_returns_none(self):
        assert PortfolioStore.resolve_path(None) is None

    def test_plain_name_resolves_to_config_dir(self):
        result = PortfolioStore.resolve_path("work")
        assert result == PORTFOLIO_CONFIG_DIR / "work.yaml"

    def test_name_with_extension_used_as_is(self):
        assert PortfolioStore.resolve_path("work.yaml") == Path("work.yaml")

    def test_path_with_separator_used_as_is(self):
        assert PortfolioStore.resolve_path("/tmp/my.yaml") == Path("/tmp/my.yaml")

    def test_relative_path_used_as_is(self):
        assert PortfolioStore.resolve_path("subdir/work") == Path("subdir/work")


# ---------------------------------------------------------------------------
# list
# ---------------------------------------------------------------------------


class TestList:
    def test_lists_yaml_files(self, runner, tmp_path):
        (tmp_path / "personal.yaml").write_text("")
        (tmp_path / "work.yaml").write_text("")
        with patch("stonks_cli.main.PORTFOLIO_CONFIG_DIR", tmp_path):
            result = runner.invoke(main, ["list"])
        assert result.exit_code == 0
        assert "personal" in result.output
        assert "work" in result.output

    def test_no_portfolios_message(self, runner, tmp_path):
        with patch("stonks_cli.main.PORTFOLIO_CONFIG_DIR", tmp_path):
            result = runner.invoke(main, ["list"])
        assert result.exit_code == 0
        assert "No portfolios found" in result.output

    def test_missing_config_dir(self, runner, tmp_path):
        missing = tmp_path / "nonexistent"
        with patch("stonks_cli.main.PORTFOLIO_CONFIG_DIR", missing):
            result = runner.invoke(main, ["list"])
        assert result.exit_code == 0
        assert "No portfolios found" in result.output

    def test_non_yaml_files_excluded(self, runner, tmp_path):
        (tmp_path / "notes.txt").write_text("")
        (tmp_path / "work.yaml").write_text("")
        with patch("stonks_cli.main.PORTFOLIO_CONFIG_DIR", tmp_path):
            result = runner.invoke(main, ["list"])
        assert "notes" not in result.output
        assert "work" in result.output


class TestVersion:
    @pytest.mark.parametrize("flag", ["--version", "-V"])
    def test_prints_version(self, runner, flag):
        result = runner.invoke(main, [flag])
        assert result.exit_code == 0
        assert __version__ in result.output


# ---------------------------------------------------------------------------
# no --portfolio flag: uses default store, opens dashboard
# ---------------------------------------------------------------------------


class TestDefaultPortfolio:
    @patch("stonks_cli.main.PortfolioApp")
    def test_no_portfolio_flag_launches_dashboard(self, mock_app_cls, runner, tmp_path):
        with (
            patch("stonks_cli.main.PORTFOLIO_CONFIG_DIR", tmp_path),
            patch(
                "stonks_cli.storage.DEFAULT_PORTFOLIO_PATH", tmp_path / "portfolio.yaml"
            ),
        ):
            result = runner.invoke(main, [])

        assert result.exit_code == 0
        mock_app_cls.assert_called_once()


# ---------------------------------------------------------------------------
# demo command
# ---------------------------------------------------------------------------


class TestDemo:
    @patch("stonks_cli.main.PortfolioApp")
    def test_demo_prints_path_and_launches_app(self, mock_app_cls, runner, tmp_path):
        demo_path = tmp_path / "stonks-demo.yaml"
        with patch("stonks_cli.main._DEMO_PORTFOLIO_PATH", demo_path):
            result = runner.invoke(main, ["demo"])

        assert result.exit_code == 0
        assert str(demo_path) in result.output
        assert demo_path.exists()
        mock_app_cls.assert_called_once()
        mock_app_cls.return_value.run.assert_called_once()

    @patch("stonks_cli.main.PortfolioApp")
    def test_demo_does_not_touch_default_portfolio(
        self, mock_app_cls, runner, tmp_path
    ):
        demo_path = tmp_path / "stonks-demo.yaml"
        default_path = tmp_path / "portfolio.yaml"
        with (
            patch("stonks_cli.main._DEMO_PORTFOLIO_PATH", demo_path),
            patch("stonks_cli.storage.DEFAULT_PORTFOLIO_PATH", default_path),
        ):
            runner.invoke(main, ["demo"])

        assert not default_path.exists()


# ---------------------------------------------------------------------------
# --log-level option
# ---------------------------------------------------------------------------


class TestLogLevel:
    def test_default_log_level_is_warning(self, runner, portfolio_file):
        with patch("stonks_cli.main.setup_logging") as mock_setup:
            invoke(runner, portfolio_file, "add", "AAPL", "10", "150.0")
        import logging

        mock_setup.assert_called_once_with(level=logging.WARNING)

    def test_debug_log_level_forwarded(self, runner, portfolio_file):
        with patch("stonks_cli.main.setup_logging") as mock_setup:
            runner.invoke(
                main,
                [
                    "--portfolio",
                    str(portfolio_file),
                    "--log-level",
                    "DEBUG",
                    "add",
                    "AAPL",
                    "10",
                    "150.0",
                ],
            )
        import logging

        mock_setup.assert_called_once_with(level=logging.DEBUG)

    def test_invalid_log_level_rejected(self, runner, portfolio_file):
        result = runner.invoke(
            main,
            [
                "--portfolio",
                str(portfolio_file),
                "--log-level",
                "VERBOSE",
                "add",
                "AAPL",
                "10",
                "150.0",
            ],
        )
        assert result.exit_code != 0


# ---------------------------------------------------------------------------
# dashboard with multiple portfolios
# ---------------------------------------------------------------------------


class TestDashboardMultiplePortfolios:
    @patch("stonks_cli.main.PortfolioApp")
    def test_dashboard_shows_separate_portfolios(self, mock_app_cls, runner, tmp_path):
        p1 = tmp_path / "p1.yaml"
        p2 = tmp_path / "p2.yaml"
        runner.invoke(main, ["--portfolio", str(p1), "add", "AAPL", "10", "150"])
        runner.invoke(main, ["--portfolio", str(p2), "add", "NVDA", "5", "800"])

        result = runner.invoke(
            main, ["--portfolio", str(p1), "--portfolio", str(p2), "dashboard"]
        )

        assert result.exit_code == 0
        _, kwargs = mock_app_cls.call_args
        portfolios = kwargs["portfolios"]
        assert len(portfolios) == 2
        all_symbols = [p.symbol for port in portfolios for p in port.positions]
        assert "AAPL" in all_symbols
        assert "NVDA" in all_symbols


# ---------------------------------------------------------------------------
# watchlist
# ---------------------------------------------------------------------------


class TestWatchlist:
    def test_add_creates_item(self, runner, portfolio_file):
        result = invoke(runner, portfolio_file, "watchlist", "add", "tsla")
        assert result.exit_code == 0, result.output
        assert "Added TSLA" in result.output
        portfolio = PortfolioStore(path=portfolio_file).load()
        assert [w.symbol for w in portfolio.watchlist] == ["TSLA"]

    def test_add_with_asset_type_and_external_id(self, runner, portfolio_file):
        result = invoke(
            runner,
            portfolio_file,
            "watchlist",
            "add",
            "LINK-USD",
            "--asset-type",
            "crypto",
            "--external-id",
            "chainlink",
        )
        assert result.exit_code == 0, result.output
        item = PortfolioStore(path=portfolio_file).load().get_watch("LINK-USD")
        assert item is not None
        assert item.asset_type == "crypto"
        assert item.external_id == "chainlink"

    def test_add_duplicate_fails(self, runner, portfolio_file):
        invoke(runner, portfolio_file, "watchlist", "add", "TSLA")
        result = invoke(runner, portfolio_file, "watchlist", "add", "tsla")
        assert result.exit_code != 0
        assert "already in the watchlist" in result.output

    def test_add_keeps_existing_positions(self, runner, portfolio_file):
        invoke(runner, portfolio_file, "add", "AAPL", "10", "150")
        invoke(runner, portfolio_file, "watchlist", "add", "TSLA")
        portfolio = PortfolioStore(path=portfolio_file).load()
        assert portfolio.get_position("AAPL") is not None
        assert portfolio.get_watch("TSLA") is not None

    def test_remove_deletes_item(self, runner, portfolio_file):
        invoke(runner, portfolio_file, "watchlist", "add", "TSLA")
        invoke(runner, portfolio_file, "watchlist", "add", "NVDA")
        result = invoke(runner, portfolio_file, "watchlist", "remove", "tsla")
        assert result.exit_code == 0, result.output
        assert "Removed TSLA" in result.output
        portfolio = PortfolioStore(path=portfolio_file).load()
        assert [w.symbol for w in portfolio.watchlist] == ["NVDA"]

    def test_remove_missing_fails(self, runner, portfolio_file):
        result = invoke(runner, portfolio_file, "watchlist", "remove", "TSLA")
        assert result.exit_code != 0
        assert "not in the watchlist" in result.output

    def test_list_empty(self, runner, portfolio_file):
        result = invoke(runner, portfolio_file, "watchlist", "list")
        assert result.exit_code == 0
        assert "Watchlist is empty." in result.output

    def test_list_prints_symbols_with_extras(self, runner, portfolio_file):
        invoke(runner, portfolio_file, "watchlist", "add", "TSLA")
        invoke(
            runner,
            portfolio_file,
            "watchlist",
            "add",
            "BTC-USD",
            "--asset-type",
            "crypto",
            "--external-id",
            "bitcoin",
        )
        result = invoke(runner, portfolio_file, "watchlist", "list")
        assert result.exit_code == 0
        assert result.output.splitlines() == ["TSLA", "BTC-USD  (crypto, bitcoin)"]

    def test_list_accepts_multiple_portfolios(self, runner, tmp_path):
        p1 = tmp_path / "p1.yaml"
        p2 = tmp_path / "p2.yaml"
        runner.invoke(main, ["-p", str(p1), "set", "name", "Work"])
        runner.invoke(main, ["-p", str(p1), "watchlist", "add", "TSLA"])
        result = runner.invoke(
            main, ["-p", str(p1), "-p", str(p2), "watchlist", "list"]
        )
        assert result.exit_code == 0, result.output
        lines = result.output.splitlines()
        assert lines[0] == "Work"
        assert "TSLA" in lines
        assert "Portfolio 2" in lines
        assert "Watchlist is empty." in lines

    def test_list_reports_corrupt_file(self, runner, portfolio_file):
        # A position missing its required fields makes PortfolioStore.load()
        # raise ValueError; the CLI must turn that into a clean error.
        portfolio_file.write_text("portfolio:\n  positions:\n    - symbol: AAPL\n")
        result = runner.invoke(
            main, ["--portfolio", str(portfolio_file), "watchlist", "list"]
        )
        assert result.exit_code != 0
        assert "missing required field" in result.output
        assert result.exception is None or isinstance(result.exception, SystemExit)


# ---------------------------------------------------------------------------
# set
# ---------------------------------------------------------------------------


class TestSet:
    def test_set_name(self, runner, portfolio_file):
        result = invoke(runner, portfolio_file, "set", "name", "My Portfolio")
        assert result.exit_code == 0, result.output
        assert "My Portfolio" in result.output
        assert PortfolioStore(path=portfolio_file).load().name == "My Portfolio"

    def test_set_name_preserves_contents(self, runner, portfolio_file):
        invoke(runner, portfolio_file, "add", "AAPL", "10", "150")
        invoke(runner, portfolio_file, "add-cash", "EUR", "100")
        invoke(runner, portfolio_file, "set", "name", "Work")
        portfolio = PortfolioStore(path=portfolio_file).load()
        assert portfolio.name == "Work"
        assert portfolio.get_position("AAPL") is not None
        assert portfolio.get_cash("EUR") is not None

    def test_clear_name(self, runner, portfolio_file):
        invoke(runner, portfolio_file, "set", "name", "Work")
        result = invoke(runner, portfolio_file, "set", "name", "--clear")
        assert result.exit_code == 0, result.output
        assert "Cleared" in result.output
        assert PortfolioStore(path=portfolio_file).load().name is None

    def test_name_requires_value_or_clear(self, runner, portfolio_file):
        result = invoke(runner, portfolio_file, "set", "name")
        assert result.exit_code != 0
        assert "NAME or --clear" in result.output

    def test_name_rejects_value_with_clear(self, runner, portfolio_file):
        result = invoke(runner, portfolio_file, "set", "name", "Work", "--clear")
        assert result.exit_code != 0
        assert "NAME or --clear" in result.output

    def test_set_base_currency(self, runner, portfolio_file):
        result = invoke(runner, portfolio_file, "set", "base-currency", "eur")
        assert result.exit_code == 0, result.output
        assert "EUR" in result.output
        assert PortfolioStore(path=portfolio_file).load().base_currency == "EUR"

    def test_set_base_currency_invalid(self, runner, portfolio_file):
        result = invoke(runner, portfolio_file, "set", "base-currency", "EURO")
        assert result.exit_code != 0
        assert "Invalid currency code" in result.output
        assert not portfolio_file.exists()


# ---------------------------------------------------------------------------
# mutating commands with several -p flags
# ---------------------------------------------------------------------------


class TestMutatingCommandsRejectMultiplePortfolios:
    @pytest.mark.parametrize(
        "args",
        [
            ["add", "AAPL", "10", "150"],
            ["remove", "AAPL", "10"],
            ["add-cash", "USD", "100"],
            ["remove-cash", "USD", "100"],
            ["watchlist", "add", "TSLA"],
            ["watchlist", "remove", "TSLA"],
            ["set", "name", "Work"],
            ["set", "base-currency", "EUR"],
        ],
        ids=lambda a: " ".join(a),
    )
    def test_rejected_and_nothing_written(self, runner, tmp_path, args):
        p1 = tmp_path / "p1.yaml"
        p2 = tmp_path / "p2.yaml"
        result = runner.invoke(main, ["-p", str(p1), "-p", str(p2), *args])
        assert result.exit_code != 0
        assert "Pass exactly one -p flag" in result.output
        assert str(p1) in result.output and str(p2) in result.output
        assert not p1.exists() and not p2.exists()

    def test_import_ibkr_rejected(self, runner, tmp_path):
        csv = tmp_path / "positions.csv"
        csv.write_text("Symbol,Position,OpenPrice,Currency\nAAPL,10,150,USD\n")
        p1 = tmp_path / "p1.yaml"
        p2 = tmp_path / "p2.yaml"
        result = runner.invoke(
            main, ["-p", str(p1), "-p", str(p2), "import", "ibkr", str(csv)]
        )
        assert result.exit_code != 0
        assert "Pass exactly one -p flag" in result.output
        assert not p1.exists() and not p2.exists()

    def test_single_portfolio_still_works(self, runner, portfolio_file):
        result = invoke(runner, portfolio_file, "add", "AAPL", "10", "150")
        assert result.exit_code == 0, result.output


# ---------------------------------------------------------------------------
# show
# ---------------------------------------------------------------------------


def _mock_snapshot(
    prices, sessions=None, exchange_codes=None, forex_rates=None, prev_closes=None
):
    """Return a MarketSnapshot for use as a build_market_snapshot mock return value."""
    return snapshot_from_maps(
        prices=prices or {},
        sessions=sessions or {},
        exchange_codes=exchange_codes or {},
        forex_rates=forex_rates or {},
        prev_closes=prev_closes or {},
    )


class TestShow:
    @patch("stonks_cli.main.build_market_snapshot")
    def test_shows_positions_with_prices(self, mock_fetch, runner, portfolio_file):
        invoke(runner, portfolio_file, "add", "AAPL", "100", "150.0")
        mock_fetch.return_value = _mock_snapshot(
            prices={"AAPL": 175.0},
            sessions={"AAPL": "regular"},
            exchange_codes={"AAPL": "NMS"},
            forex_rates={"USD": {"USD": 1.0}},
        )

        result = invoke(runner, portfolio_file, "show")

        assert result.exit_code == 0
        assert "AAPL" in result.output
        assert "175.00" in result.output
        assert "17,500.00" in result.output  # market value
        assert "+2,500.00" in result.output  # unrealized P&L

    @patch("stonks_cli.main.build_market_snapshot")
    def test_json_output(self, mock_fetch, runner, portfolio_file):
        invoke(runner, portfolio_file, "add", "AAPL", "100", "150.0")
        mock_fetch.return_value = _mock_snapshot(
            prices={"AAPL": 175.0},
            exchange_codes={"AAPL": "NMS"},
            forex_rates={"USD": {"USD": 1.0}},
        )

        result = invoke(runner, portfolio_file, "show", "--json")

        assert result.exit_code == 0
        (pf,) = json.loads(result.output)["portfolios"]
        (row,) = pf["rows"]
        assert row["symbol"] == "AAPL"
        assert row["market_value"] == 17500.0
        assert pf["totals"]["unrealized_pnl"] == 2500.0

    @patch("stonks_cli.main.build_market_snapshot")
    def test_wide_output_adds_columns(self, mock_fetch, runner, portfolio_file):
        invoke(runner, portfolio_file, "add", "AAPL", "100", "150.0")
        mock_fetch.return_value = _mock_snapshot(
            prices={"AAPL": 175.0}, forex_rates={"USD": {"USD": 1.0}}
        )

        compact = invoke(runner, portfolio_file, "show")
        wide = invoke(runner, portfolio_file, "show", "--wide")

        assert wide.exit_code == 0
        assert "Weight" not in compact.output
        header, _, aapl, total = wide.output.splitlines()[:4]
        assert header.split("  ")[-1].strip() == "Weight"
        # Base Value, Unrealized P&L, P&L % and Weight of the only position
        assert aapl.split()[-4:] == ["17,500.00", "+2,500.00", "+16.67%", "100.00%"]
        assert total.split()[-4:] == ["17,500.00", "+2,500.00", "+16.67%", "--"]

    @patch("stonks_cli.main.build_market_snapshot")
    def test_json_output_for_empty_portfolio(self, mock_fetch, runner, portfolio_file):
        result = invoke(runner, portfolio_file, "show", "--json")

        assert result.exit_code == 0
        (pf,) = json.loads(result.output)["portfolios"]
        assert pf["rows"] == []
        mock_fetch.assert_not_called()

    @patch("stonks_cli.main.build_market_snapshot")
    def test_empty_portfolio_message(self, mock_fetch, runner, portfolio_file):
        result = invoke(runner, portfolio_file, "show")

        assert result.exit_code == 0
        assert "empty" in result.output.lower()
        mock_fetch.assert_not_called()

    @patch("stonks_cli.main.build_market_snapshot")
    def test_missing_price_shows_na(self, mock_fetch, runner, portfolio_file):
        invoke(runner, portfolio_file, "add", "AAPL", "50", "100.0")
        mock_fetch.return_value = _mock_snapshot(
            prices={},
            forex_rates={"USD": {"USD": 1.0}},
        )

        result = invoke(runner, portfolio_file, "show")

        assert result.exit_code == 0
        assert "N/A" in result.output

    @patch("stonks_cli.main.build_market_snapshot")
    def test_cash_only_portfolio(self, mock_fetch, runner, portfolio_file):
        invoke(runner, portfolio_file, "add-cash", "USD", "5000")
        mock_fetch.return_value = _mock_snapshot(
            prices={},
            forex_rates={"USD": {"USD": 1.0}},
        )

        result = invoke(runner, portfolio_file, "show")

        assert result.exit_code == 0
        assert "USD" in result.output
        assert "Cash" in result.output
        assert "5,000.00" in result.output

    @patch("stonks_cli.main.build_market_snapshot")
    def test_negative_pnl(self, mock_fetch, runner, portfolio_file):
        invoke(runner, portfolio_file, "add", "AAPL", "10", "200.0")
        mock_fetch.return_value = _mock_snapshot(
            prices={"AAPL": 150.0},
            sessions={"AAPL": "regular"},
            exchange_codes={"AAPL": "NMS"},
            forex_rates={"USD": {"USD": 1.0}},
        )

        result = invoke(runner, portfolio_file, "show")

        assert result.exit_code == 0
        assert "-500.00" in result.output

    @patch("stonks_cli.main.build_market_snapshot")
    def test_session_badge_pre(self, mock_fetch, runner, portfolio_file):
        invoke(runner, portfolio_file, "add", "AAPL", "10", "150.0")
        mock_fetch.return_value = _mock_snapshot(
            prices={"AAPL": 155.0},
            sessions={"AAPL": "pre"},
            exchange_codes={"AAPL": "NMS"},
            forex_rates={"USD": {"USD": 1.0}},
        )

        result = invoke(runner, portfolio_file, "show")

        assert "PRE" in result.output
        assert "AAPL PRE" not in result.output
        assert "155.00 PRE" in result.output

    @patch("stonks_cli.main.build_market_snapshot")
    def test_session_badge_post(self, mock_fetch, runner, portfolio_file):
        invoke(runner, portfolio_file, "add", "AAPL", "10", "150.0")
        mock_fetch.return_value = _mock_snapshot(
            prices={"AAPL": 155.0},
            sessions={"AAPL": "post"},
            exchange_codes={"AAPL": "NMS"},
            forex_rates={"USD": {"USD": 1.0}},
        )

        result = invoke(runner, portfolio_file, "show")

        assert "AH" in result.output
        assert "AAPL AH" not in result.output
        assert "155.00 AH" in result.output

    @patch("stonks_cli.main.build_market_snapshot")
    def test_session_badge_closed(self, mock_fetch, runner, portfolio_file):
        invoke(runner, portfolio_file, "add", "AAPL", "10", "150.0")
        mock_fetch.return_value = _mock_snapshot(
            prices={"AAPL": 155.0},
            sessions={"AAPL": "closed"},
            exchange_codes={"AAPL": "NMS"},
            forex_rates={"USD": {"USD": 1.0}},
        )

        result = invoke(runner, portfolio_file, "show")

        assert "CLS" in result.output
        assert "AAPL CLS" not in result.output
        assert "155.00 CLS" in result.output

    @patch("stonks_cli.main.build_market_snapshot")
    def test_multi_portfolio(self, mock_fetch, runner, tmp_path):
        p1 = tmp_path / "p1.yaml"
        p2 = tmp_path / "p2.yaml"
        runner.invoke(main, ["--portfolio", str(p1), "add", "AAPL", "10", "150"])
        runner.invoke(main, ["--portfolio", str(p2), "add", "NVDA", "5", "800"])
        mock_fetch.return_value = _mock_snapshot(
            prices={"AAPL": 175.0, "NVDA": 950.0},
            sessions={"AAPL": "regular", "NVDA": "regular"},
            exchange_codes={"AAPL": "NMS", "NVDA": "NMS"},
            forex_rates={"USD": {"USD": 1.0}},
        )

        result = runner.invoke(
            main, ["--portfolio", str(p1), "--portfolio", str(p2), "show"]
        )

        assert result.exit_code == 0
        assert "Portfolio 1" in result.output
        assert "Portfolio 2" in result.output
        assert "AAPL" in result.output
        assert "NVDA" in result.output

    @patch("stonks_cli.main.build_market_snapshot")
    def test_total_shows_na_when_price_missing(
        self, mock_fetch, runner, portfolio_file
    ):
        invoke(runner, portfolio_file, "add", "AAPL", "10", "150.0")
        mock_fetch.return_value = _mock_snapshot(
            prices={},
            forex_rates={"USD": {"USD": 1.0}},
        )

        result = invoke(runner, portfolio_file, "show")

        # TOTAL row shows "--" for a total it cannot compute.
        lines = result.output.strip().split("\n")
        total_line = [ln for ln in lines if ln.startswith("TOTAL")]
        assert total_line
        assert "--" in total_line[0]

    @patch("stonks_cli.main.build_market_snapshot")
    def test_daily_change_shown(self, mock_fetch, runner, portfolio_file):
        invoke(runner, portfolio_file, "add", "AAPL", "10", "150.0")
        mock_fetch.return_value = _mock_snapshot(
            prices={"AAPL": 110.0},
            sessions={"AAPL": "regular"},
            exchange_codes={"AAPL": "NMS"},
            forex_rates={"USD": {"USD": 1.0}},
            prev_closes={"AAPL": 100.0},
        )

        result = invoke(runner, portfolio_file, "show")

        assert result.exit_code == 0
        assert "+10.00%" in result.output

    @patch("stonks_cli.main.build_market_snapshot")
    def test_daily_change_suppressed_for_closed_session(
        self, mock_fetch, runner, portfolio_file
    ):
        invoke(runner, portfolio_file, "add", "AAPL", "10", "150.0")
        mock_fetch.return_value = _mock_snapshot(
            prices={"AAPL": 110.0},
            sessions={"AAPL": "closed"},
            exchange_codes={"AAPL": "NMS"},
            forex_rates={"USD": {"USD": 1.0}},
            prev_closes={"AAPL": 100.0},
        )

        result = invoke(runner, portfolio_file, "show")

        assert result.exit_code == 0
        assert "+10.00%" not in result.output


# ---------------------------------------------------------------------------
# format_show_table unit tests
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# detail
# ---------------------------------------------------------------------------


class TestDetail:
    @patch("stonks_cli.stock_detail.StockDetailFetcher")
    @patch("stonks_cli.show_detail.format_detail", return_value="AAPL detail output")
    def test_detail_prints_output(self, mock_fmt, mock_fetcher_cls, runner):
        result = runner.invoke(main, ["detail", "AAPL"])
        assert result.exit_code == 0
        assert "AAPL detail output" in result.output

    @patch("stonks_cli.stock_detail.StockDetailFetcher")
    @patch("stonks_cli.show_detail.format_detail")
    def test_detail_calls_fetcher_with_symbol(self, mock_fmt, mock_fetcher_cls, runner):
        mock_fmt.return_value = "output"
        runner.invoke(main, ["detail", "MSFT"])
        mock_fetcher_cls.return_value.fetch_stock_detail.assert_called_once_with("MSFT")

    @patch("stonks_cli.stock_detail.StockDetailFetcher")
    @patch("stonks_cli.show_detail.format_detail")
    def test_detail_passes_fetched_data_to_formatter(
        self, mock_fmt, mock_fetcher_cls, runner
    ):
        sentinel = object()
        mock_fetcher_cls.return_value.fetch_stock_detail.return_value = sentinel
        mock_fmt.return_value = "out"
        runner.invoke(main, ["detail", "IBM"])
        mock_fmt.assert_called_once_with(sentinel)

    @patch("stonks_cli.stock_detail.StockDetailFetcher")
    def test_detail_json_output(self, mock_fetcher_cls, runner):
        from tests.test_show_detail import _MINIMAL

        mock_fetcher_cls.return_value.fetch_stock_detail.return_value = _MINIMAL
        result = runner.invoke(main, ["detail", "AAPL", "--json"])
        assert result.exit_code == 0
        data = json.loads(result.output)
        assert data["symbol"] == "AAPL"
        assert data["valuation"]["trailingPE"] == 32.5

    @patch("stonks_cli.stock_detail.StockDetailFetcher")
    @patch("stonks_cli.show_detail.format_detail")
    def test_detail_fetch_error_shows_click_exception(
        self, mock_fmt, mock_fetcher_cls, runner
    ):
        mock_fetcher_cls.return_value.fetch_stock_detail.side_effect = RuntimeError(
            "timeout"
        )
        result = runner.invoke(main, ["detail", "AAPL"])
        assert result.exit_code != 0
        assert "Failed to fetch detail for AAPL" in result.output


# ---------------------------------------------------------------------------
# feed
# ---------------------------------------------------------------------------


class TestFeed:
    @patch("stonks_cli.news_fetcher.NewsFetcher")
    @patch("stonks_cli.show_news.format_news", return_value="AAPL news output")
    def test_feed_prints_output(self, mock_fmt, mock_fetcher_cls, runner):
        result = runner.invoke(main, ["feed", "AAPL"])
        assert result.exit_code == 0
        assert "AAPL news output" in result.output

    @patch("stonks_cli.news_fetcher.NewsFetcher")
    @patch("stonks_cli.show_news.format_news")
    def test_feed_calls_fetcher_with_symbol(self, mock_fmt, mock_fetcher_cls, runner):
        mock_fmt.return_value = "output"
        runner.invoke(main, ["feed", "MSFT"])
        mock_fetcher_cls.return_value.fetch.assert_called_once_with("MSFT", limit=10)

    @patch("stonks_cli.news_fetcher.NewsFetcher")
    def test_feed_json_output(self, mock_fetcher_cls, runner):
        from stonks_cli.news_fetcher import NewsItem

        mock_fetcher_cls.return_value.fetch.return_value = [
            NewsItem("Apple ships", "Reuters", "Dec 24 10:00", "https://x/1", 1)
        ]
        result = runner.invoke(main, ["feed", "AAPL", "--json"])
        assert result.exit_code == 0
        data = json.loads(result.output)
        assert data["symbol"] == "AAPL"
        assert data["items"][0]["headline"] == "Apple ships"

    @patch("stonks_cli.news_fetcher.NewsFetcher")
    @patch("stonks_cli.show_news.format_news")
    def test_feed_fetch_error_shows_click_exception(
        self, mock_fmt, mock_fetcher_cls, runner
    ):
        mock_fetcher_cls.return_value.fetch.side_effect = RuntimeError("timeout")
        result = runner.invoke(main, ["feed", "AAPL"])
        assert result.exit_code != 0
        assert "Failed to fetch news for AAPL" in result.output


# ---------------------------------------------------------------------------
# format_show_table unit tests
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# import ibkr
# ---------------------------------------------------------------------------


class TestImportIbkr:
    def _csv(self, tmp_path: Path, content: str) -> Path:
        import textwrap

        p = tmp_path / "positions.csv"
        p.write_text(textwrap.dedent(content), encoding="utf-8")
        return p

    def test_imports_positions_into_empty_portfolio(
        self, runner, portfolio_file, tmp_path
    ):
        csv = self._csv(
            tmp_path,
            """\
            Symbol,Quantity,CostBasisPrice,CurrencyPrimary,ListingExchange
            AAPL,10,175.50,USD,NASDAQ
            MSFT,5,350.00,USD,NASDAQ
            """,
        )
        result = invoke(runner, portfolio_file, "import", "ibkr", str(csv))
        assert result.exit_code == 0
        assert "Imported 2" in result.output

        portfolio = PortfolioStore(path=portfolio_file).load()
        assert len(portfolio.positions) == 2
        aapl = portfolio.get_position("AAPL")
        assert aapl is not None
        assert aapl.quantity == pytest.approx(10.0)
        assert aapl.avg_cost == pytest.approx(175.50)

    def test_duplicate_symbols_are_merged(self, runner, portfolio_file, tmp_path):
        """The same stock held in two accounts appears twice in the export.
        Appending both used to write a file Portfolio() refuses to load."""
        csv = self._csv(
            tmp_path,
            """\
            Symbol,Quantity,CostBasisPrice,CurrencyPrimary,ListingExchange
            AAPL,10,100.00,USD,NASDAQ
            MSFT,5,350.00,USD,NASDAQ
            AAPL,5,160.00,USD,NASDAQ
            """,
        )
        result = invoke(runner, portfolio_file, "import", "ibkr", str(csv))
        assert result.exit_code == 0, result.output
        assert "Imported 2" in result.output
        assert "Merged duplicate rows for: AAPL" in result.output

        portfolio = PortfolioStore(path=portfolio_file).load()  # must not raise
        aapl = portfolio.get_position("AAPL")
        assert aapl is not None
        assert aapl.quantity == pytest.approx(15.0)
        assert aapl.avg_cost == pytest.approx(120.0)  # (10*100 + 5*160) / 15

    def test_duplicate_symbol_with_other_currency_is_skipped(
        self, runner, portfolio_file, tmp_path
    ):
        csv = self._csv(
            tmp_path,
            """\
            Symbol,Quantity,CostBasisPrice,CurrencyPrimary,ListingExchange
            AAPL,10,100.00,USD,NASDAQ
            AAPL,5,90.00,EUR,NASDAQ
            """,
        )
        result = invoke(runner, portfolio_file, "import", "ibkr", str(csv))
        assert result.exit_code == 0, result.output
        assert "Skipped 1 row(s)" in result.output
        assert "currency EUR differs" in result.output
        portfolio = PortfolioStore(path=portfolio_file).load()
        assert portfolio.get_position("AAPL").quantity == pytest.approx(10.0)

    def test_exchange_suffix_applied_to_symbol(self, runner, portfolio_file, tmp_path):
        csv = self._csv(
            tmp_path,
            """\
            Symbol,Quantity,CostBasisPrice,CurrencyPrimary,ListingExchange
            BP,200,452.30,GBP,LSE
            OR,15,368.40,EUR,SBF
            """,
        )
        invoke(runner, portfolio_file, "import", "ibkr", str(csv))

        portfolio = PortfolioStore(path=portfolio_file).load()
        assert portfolio.get_position("BP.L") is not None
        assert portfolio.get_position("OR.PA") is not None

    def test_currency_stored_correctly(self, runner, portfolio_file, tmp_path):
        csv = self._csv(
            tmp_path,
            """\
            Symbol,Quantity,CostBasisPrice,CurrencyPrimary,ListingExchange
            BP,200,452.30,GBP,LSE
            """,
        )
        invoke(runner, portfolio_file, "import", "ibkr", str(csv))

        portfolio = PortfolioStore(path=portfolio_file).load()
        pos = portfolio.get_position("BP.L")
        assert pos is not None
        assert pos.currency == "GBP"

    def test_no_prompt_when_portfolio_is_empty(self, runner, portfolio_file, tmp_path):
        csv = self._csv(
            tmp_path,
            """\
            Symbol,Quantity,CostBasisPrice
            AAPL,10,175.00
            """,
        )
        result = invoke(runner, portfolio_file, "import", "ibkr", str(csv))
        assert result.exit_code == 0
        assert "Replace" not in result.output

    def test_prompt_shown_when_portfolio_has_positions(
        self, runner, portfolio_file, tmp_path
    ):
        invoke(runner, portfolio_file, "add", "NVDA", "5", "600.0")
        csv = self._csv(
            tmp_path,
            """\
            Symbol,Quantity,CostBasisPrice
            AAPL,10,175.00
            """,
        )
        result = runner.invoke(
            main,
            ["--portfolio", str(portfolio_file), "import", "ibkr", str(csv)],
            input="y\n",
        )
        assert result.exit_code == 0
        assert "Replace" in result.output

    def test_confirm_yes_replaces_existing_positions(
        self, runner, portfolio_file, tmp_path
    ):
        invoke(runner, portfolio_file, "add", "NVDA", "5", "600.0")
        csv = self._csv(
            tmp_path,
            """\
            Symbol,Quantity,CostBasisPrice
            AAPL,10,175.00
            """,
        )
        runner.invoke(
            main,
            ["--portfolio", str(portfolio_file), "import", "ibkr", str(csv)],
            input="y\n",
        )
        portfolio = PortfolioStore(path=portfolio_file).load()
        assert portfolio.get_position("NVDA") is None
        assert portfolio.get_position("AAPL") is not None

    def test_confirm_no_aborts_import(self, runner, portfolio_file, tmp_path):
        invoke(runner, portfolio_file, "add", "NVDA", "5", "600.0")
        csv = self._csv(
            tmp_path,
            """\
            Symbol,Quantity,CostBasisPrice
            AAPL,10,175.00
            """,
        )
        result = runner.invoke(
            main,
            ["--portfolio", str(portfolio_file), "import", "ibkr", str(csv)],
            input="n\n",
        )
        assert result.exit_code != 0
        portfolio = PortfolioStore(path=portfolio_file).load()
        assert portfolio.get_position("NVDA") is not None
        assert portfolio.get_position("AAPL") is None

    def test_invalid_csv_shows_error(self, runner, portfolio_file, tmp_path):
        csv = self._csv(
            tmp_path,
            """\
            Symbol,Quantity
            AAPL,10
            """,
        )
        result = invoke(runner, portfolio_file, "import", "ibkr", str(csv))
        assert result.exit_code != 0
        assert "Error" in result.output

    def test_no_valid_positions_shows_error(self, runner, portfolio_file, tmp_path):
        csv = self._csv(
            tmp_path,
            """\
            Symbol,Quantity,CostBasisPrice,AssetClass
            EURUSD,1000,1.10,CASH
            """,
        )
        result = invoke(runner, portfolio_file, "import", "ibkr", str(csv))
        assert result.exit_code != 0
        assert "Error" in result.output

    def test_nonexistent_file_shows_error(self, runner, portfolio_file, tmp_path):
        result = invoke(
            runner, portfolio_file, "import", "ibkr", str(tmp_path / "missing.csv")
        )
        assert result.exit_code != 0


class TestFormatShowTable:
    def test_columns_are_aligned(self):
        portfolio = Portfolio(
            positions=[Position("AAPL", 100, 150.0)],
            base_currency="USD",
        )
        table = format_show_table(
            portfolio,
            _mock_snapshot(
                prices={"AAPL": 175.0},
                sessions={"AAPL": "regular"},
                exchange_codes={"AAPL": "NMS"},
                forex_rates={"USD": {"USD": 1.0}},
            ),
        )
        lines = table.split("\n")
        # All data lines should have the same length (padded).
        header_len = len(lines[0])
        total_lines = [ln for ln in lines if ln.startswith("TOTAL")]
        assert total_lines, "Expected a TOTAL row in the table output"
        for line in lines[1:]:
            if line.startswith("-"):
                assert len(line) == header_len
                continue
            if line.startswith("TOTAL"):
                break
            assert len(line) == header_len

    def test_total_computed_correctly(self):
        portfolio = Portfolio(
            positions=[
                Position("AAPL", 10, 100.0),
                Position("NVDA", 5, 200.0),
            ],
            cash=[CashPosition("USD", 1000.0)],
            base_currency="USD",
        )
        table = format_show_table(
            portfolio,
            _mock_snapshot(
                prices={"AAPL": 150.0, "NVDA": 300.0},
                forex_rates={"USD": {"USD": 1.0}},
            ),
        )
        # AAPL: 10*150=1500, NVDA: 5*300=1500, cash: 1000 -> total: 4000
        assert "4,000.00" in table

    def test_cash_row_pnl_is_dashes(self):
        portfolio = Portfolio(
            cash=[CashPosition("EUR", 2000.0)],
            base_currency="USD",
        )
        table = format_show_table(
            portfolio,
            _mock_snapshot(
                prices={},
                forex_rates={"USD": {"EUR": 1.08}},
            ),
        )
        assert "--" in table
        assert "Cash" in table

    def test_daily_chg_column_present_and_computed(self):
        portfolio = Portfolio(
            positions=[Position("AAPL", 10, 100.0)],
            base_currency="USD",
        )
        table = format_show_table(
            portfolio,
            _mock_snapshot(
                prices={"AAPL": 110.0},
                sessions={"AAPL": "regular"},
                forex_rates={"USD": {"USD": 1.0}},
                prev_closes={"AAPL": 100.0},
            ),
        )
        assert "Daily Chg" in table
        assert "+10.00%" in table

    def test_daily_chg_suppressed_for_closed_session(self):
        portfolio = Portfolio(
            positions=[Position("AAPL", 10, 100.0)],
            base_currency="USD",
        )
        table = format_show_table(
            portfolio,
            _mock_snapshot(
                prices={"AAPL": 110.0},
                sessions={"AAPL": "closed"},
                forex_rates={"USD": {"USD": 1.0}},
                prev_closes={"AAPL": 100.0},
            ),
        )
        assert "+10.00%" not in table
        assert "--" in table

    def test_watchlist_row_included_in_table(self):
        """Watchlist items render as rows in the show table (WATCHLIST branch)."""
        from stonks_cli.models import WatchlistItem

        portfolio = Portfolio(
            watchlist=[WatchlistItem(symbol="TSLA")],
            base_currency="USD",
        )
        table = format_show_table(
            portfolio,
            _mock_snapshot(
                prices={"TSLA": 250.0},
                sessions={"TSLA": "regular"},
                forex_rates={"USD": {"USD": 1.0}},
                prev_closes={"TSLA": 240.0},
            ),
        )
        tsla = next(line for line in table.splitlines() if line.startswith("TSLA"))
        # Same "--" as the dashboard for columns a watchlist row lacks.
        assert tsla.split()[2:4] == ["--", "--"]


class TestAddValidation:
    """Regression: `stonks add` set the currency and asset type after the
    model's checks had run, so bad values reached the portfolio file."""

    def test_blank_currency_is_rejected(self, runner, portfolio_file):
        result = invoke(
            runner, portfolio_file, "add", "ZZZ", "1", "10", "--currency", " "
        )
        assert result.exit_code != 0
        assert "Currency cannot be empty" in result.output
        # The file is still loadable.
        assert invoke(runner, portfolio_file, "show").exit_code == 0

    def test_asset_type_is_lowercased(self, runner, portfolio_file):
        invoke(
            runner,
            portfolio_file,
            "add",
            "BTC-USD",
            "1",
            "10",
            "--asset-type",
            "Crypto",
        )
        pos = PortfolioStore(path=portfolio_file).load().get_position("BTC-USD")
        assert pos is not None
        assert pos.asset_type == "crypto"

    def test_watchlist_add_tags_crypto(self, runner, portfolio_file):
        invoke(runner, portfolio_file, "watchlist", "add", "ETH-USD")
        item = PortfolioStore(path=portfolio_file).load().get_watch("ETH-USD")
        assert item is not None
        assert item.asset_type == "crypto"
