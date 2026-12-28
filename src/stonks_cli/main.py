"""CLI entry point for the stonks portfolio tracker."""

import json
import logging
import os
import tempfile
from collections.abc import Callable
from pathlib import Path

import click

from stonks_cli import __version__
from stonks_cli.app import DEFAULT_REFRESH_INTERVAL, PortfolioApp
from stonks_cli.exchanges import is_crypto_symbol
from stonks_cli.helpers import fmt_qty
from stonks_cli.log import setup_logging
from stonks_cli.market import MarketSnapshot, build_market_snapshot
from stonks_cli.models import Portfolio
from stonks_cli.serialize import show_data, to_json
from stonks_cli.serve import (
    DEFAULT_HOST,
    DEFAULT_PORT,
    SERVE_ARGS_ENV,
    child_command,
    dashboard_args,
    is_loopback,
    is_wildcard,
)
from stonks_cli.show import format_show_table
from stonks_cli.storage import (
    PORTFOLIO_CONFIG_DIR,
    PortfolioConflictError,
    PortfolioStore,
    seed_demo_portfolio,
)

_DEMO_PORTFOLIO_PATH = Path(tempfile.gettempdir()) / "stonks-demo.yaml"


def _load_portfolios(stores: list[PortfolioStore]) -> list[Portfolio]:
    """Load all portfolios from *stores*."""
    return [store.load() for store in stores]


def _is_empty(portfolios: list[Portfolio]) -> bool:
    """Return True when every portfolio has no positions, cash, or watchlist items."""
    return not any(p.positions or p.cash or p.watchlist for p in portfolios)


def _load_mutate_save(
    store: PortfolioStore, fn: Callable[[Portfolio], object]
) -> Portfolio:
    """Load *store*, apply *fn*, persist, and return the mutated portfolio.

    Raises:
        click.ClickException: If loading or applying *fn* raises ``ValueError``.
    """
    try:
        portfolio = store.load()
        fn(portfolio)
        store.save(portfolio)
    except (ValueError, PortfolioConflictError) as exc:
        raise click.ClickException(str(exc)) from exc
    return portfolio


def _mutable_store(ctx: click.Context) -> PortfolioStore:
    """Return the single store a mutating command should write to.

    Mutating commands (``add``, ``remove``, ``watchlist``, ``set``, ...)
    operate on exactly one portfolio file.  Passing several ``-p`` flags
    would be ambiguous, so it is rejected instead of silently picking the
    first one.
    """
    stores: list[PortfolioStore] = ctx.obj["stores"]
    if len(stores) > 1:
        names = ", ".join(str(s.path) for s in stores)
        raise click.ClickException(
            f"'{ctx.command.name}' modifies a single portfolio but "
            f"{len(stores)} were given (-p {names}). Pass exactly one -p flag."
        )
    return stores[0]


@click.group(invoke_without_command=True)
@click.version_option(__version__, "--version", "-V")
@click.option(
    "-p",
    "--portfolio",
    type=click.Path(),
    multiple=True,
    help=(
        "Portfolio YAML file or name (repeatable). "
        "A plain name (e.g. 'work') resolves to "
        "~/.config/stonks/<name>.yaml. "
        "Defaults to ~/.config/stonks/portfolio.yaml."
    ),
)
@click.option(
    "--log-level",
    default="WARNING",
    show_default=True,
    type=click.Choice(["DEBUG", "INFO", "WARNING", "ERROR"], case_sensitive=False),
    help="Minimum log level written to file and stderr.",
)
@click.pass_context
def main(ctx: click.Context, portfolio: tuple[str, ...], log_level: str) -> None:
    """CLI tool for tracking an investment portfolio."""
    setup_logging(level=getattr(logging, log_level.upper()))
    ctx.ensure_object(dict)
    if not portfolio:
        stores = [PortfolioStore()]
    else:
        stores = [
            PortfolioStore(path=PortfolioStore.resolve_path(p)) for p in portfolio
        ]
    ctx.obj["stores"] = stores
    ctx.obj["log_level"] = log_level.upper()
    if ctx.invoked_subcommand is None:
        ctx.invoke(dashboard)


def _positive(ctx: click.Context, param: click.Parameter, value: float) -> float:
    if value <= 0:
        raise click.BadParameter("must be a positive number")
    return value


@main.command()
@click.argument("symbol")
@click.argument("quantity", type=float, callback=_positive)
@click.argument("price", type=float, callback=_positive)
@click.option(
    "--currency",
    default=None,
    help="ISO 4217 code of the position (default USD; ignored when topping up).",
)
@click.option(
    "--asset-type",
    "asset_type",
    default=None,
    help=(
        "Asset class, e.g. 'crypto'.  Symbols like BTC-USD are tagged crypto "
        "automatically."
    ),
)
@click.option(
    "--external-id",
    "external_id",
    default=None,
    help="Provider-specific ID (e.g. CoinGecko coin ID) for unambiguous lookup.",
)
@click.pass_context
def add(
    ctx: click.Context,
    symbol: str,
    quantity: float,
    price: float,
    currency: str | None,
    asset_type: str | None,
    external_id: str | None,
) -> None:
    """Add QUANTITY units of SYMBOL bought at PRICE to the portfolio.

    QUANTITY may be fractional (e.g. 0.5 for half a bitcoin).  A new
    crypto position is tagged ``asset_type: crypto`` and its CoinGecko
    coin ID is filled in from the bundled coin map when known.
    """
    store = _mutable_store(ctx)

    def mutate(p: Portfolio) -> None:
        existing = p.get_position(symbol)
        p.add_position(symbol, quantity, price)
        if existing is not None:
            return  # top-up: keep the existing currency/type/id
        pos = p.get_position(symbol)
        assert pos is not None
        if currency:
            pos.currency = currency.strip().upper()
        pos.asset_type = asset_type or ("crypto" if is_crypto_symbol(symbol) else None)
        if pos.asset_type == "crypto":
            from stonks_cli.crypto_fetcher import resolve_coin_id

            pos.external_id = external_id or resolve_coin_id(symbol)
        else:
            pos.external_id = external_id

    portfolio = _load_mutate_save(store, mutate)
    pos = portfolio.get_position(symbol)
    if pos is None:
        raise click.ClickException(
            f"Position '{symbol.upper()}' not found after adding"
        )
    tag = f", {pos.asset_type}" if pos.asset_type else ""
    click.echo(
        f"Added {fmt_qty(quantity)} * {symbol.upper()} @ {price:.2f}  "
        f"(position: {fmt_qty(pos.quantity)} shares, "
        f"avg cost {pos.avg_cost:.2f}{tag})"
    )


@main.command()
@click.argument("symbol")
@click.argument("quantity", type=float, callback=_positive)
@click.pass_context
def remove(ctx: click.Context, symbol: str, quantity: float) -> None:
    """Remove QUANTITY units of SYMBOL from the portfolio.

    QUANTITY may be fractional.  Removing the whole holding deletes the
    position.
    """
    store = _mutable_store(ctx)
    _load_mutate_save(store, lambda p: p.remove_position(symbol, quantity))
    click.echo(f"Removed {fmt_qty(quantity)} * {symbol.upper()}")


@main.command()
@click.option(
    "--refresh",
    default=DEFAULT_REFRESH_INTERVAL,
    show_default=True,
    type=float,
    help="Price refresh interval in seconds.",
)
@click.option(
    "--read-only",
    is_flag=True,
    help="View only: disable adding, editing and removing holdings.",
)
@click.pass_context
def dashboard(ctx: click.Context, refresh: float, read_only: bool) -> None:
    """Display the current portfolio with live prices and P&L."""
    stores: list[PortfolioStore] = ctx.obj["stores"]
    portfolios = _load_portfolios(stores)
    PortfolioApp(
        portfolios=portfolios,
        prices={},
        forex_rates={},
        refresh_interval=refresh,
        stores=stores,
        read_only=read_only,
    ).run()


@main.command()
@click.option(
    "--refresh",
    default=DEFAULT_REFRESH_INTERVAL,
    show_default=True,
    type=float,
    help="Price refresh interval in seconds.",
)
def demo(refresh: float) -> None:
    """Launch the TUI with a sample demo portfolio stored in the temp dir."""
    seed_demo_portfolio(_DEMO_PORTFOLIO_PATH)
    click.echo(f"Demo portfolio created at {_DEMO_PORTFOLIO_PATH}")
    store = PortfolioStore(path=_DEMO_PORTFOLIO_PATH)
    portfolio = store.load()
    PortfolioApp(
        portfolios=[portfolio],
        prices={},
        forex_rates={},
        refresh_interval=refresh,
        stores=[store],
    ).run()


@main.command()
@click.option(
    "--host",
    default=DEFAULT_HOST,
    show_default=True,
    help="Address to listen on; anything but loopback exposes the dashboard.",
)
@click.option("--port", default=DEFAULT_PORT, show_default=True, type=int)
@click.option(
    "--public-url",
    default=None,
    help="URL the browser uses to reach the server, e.g. behind a reverse proxy.",
)
@click.option(
    "--refresh",
    default=DEFAULT_REFRESH_INTERVAL,
    show_default=True,
    type=float,
    help="Price refresh interval in seconds.",
)
@click.option(
    "--allow-edits",
    is_flag=True,
    help="Let browser users add, edit and remove holdings (read-only otherwise).",
)
@click.pass_context
def serve(
    ctx: click.Context,
    host: str,
    port: int,
    public_url: str | None,
    refresh: float,
    allow_edits: bool,
) -> None:
    """Serve the dashboard in a web browser (needs the 'serve' extra).

    There is no authentication: put a reverse proxy with basic auth and TLS
    in front before listening beyond this machine.
    """
    try:
        from stonks_cli.serve_server import StonksServer
    except ImportError as exc:
        raise click.ClickException(
            "stonks serve needs textual-serve: "
            "pipx install 'stonks-cli[serve]' (or pip install 'stonks-cli[serve]')"
        ) from exc
    if public_url is None and is_wildcard(host):
        # The page would send browsers to ws://0.0.0.0, which no browser
        # can reach, and the Host check needs the name they use.
        raise click.UsageError(
            f"--host {host} listens on every address; pass the one browsers "
            "use, e.g. --public-url http://192.168.1.20:8000"
        )
    stores: list[PortfolioStore] = ctx.obj["stores"]
    # Fail here, in the terminal, rather than in every browser tab.
    try:
        _load_portfolios(stores)
    except (OSError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    if not is_loopback(host):
        click.echo(
            f"Warning: listening on {host} without authentication; anyone who "
            "can reach it sees your portfolio. Use a reverse proxy with auth.",
            err=True,
        )
    os.environ[SERVE_ARGS_ENV] = json.dumps(
        dashboard_args(
            [store.path for store in stores],
            refresh,
            read_only=not allow_edits,
            log_level=ctx.obj["log_level"],
        )
    )
    server = StonksServer(child_command(), host=host, port=port, public_url=public_url)
    try:
        server.serve()
    except OSError as exc:
        # Most often the port is taken; a traceback would bury that.
        raise click.ClickException(
            f"cannot listen on {host}:{port}: {exc.strerror or exc}. "
            "Pick another --port or --host."
        ) from exc


@main.command("add-cash")
@click.argument("currency")
@click.argument("amount", type=float)
@click.pass_context
def add_cash(ctx: click.Context, currency: str, amount: float) -> None:
    """Add AMOUNT of CURRENCY cash to the portfolio."""
    store = _mutable_store(ctx)
    portfolio = _load_mutate_save(store, lambda p: p.add_cash(currency, amount))
    cash = portfolio.get_cash(currency)
    if cash is None:
        raise click.ClickException(
            f"Cash position '{currency.upper()}' not found after adding"
        )
    click.echo(f"Added {amount:.2f} {currency.upper()}  (total: {cash.amount:.2f})")


@main.command("remove-cash")
@click.argument("currency")
@click.argument("amount", type=float)
@click.pass_context
def remove_cash(ctx: click.Context, currency: str, amount: float) -> None:
    """Remove AMOUNT of CURRENCY cash from the portfolio."""
    store = _mutable_store(ctx)
    _load_mutate_save(store, lambda p: p.remove_cash(currency, amount))
    click.echo(f"Removed {amount:.2f} {currency.upper()}")


_JSON_OPTION = click.option(
    "--json", "as_json", is_flag=True, help="Print JSON instead of text."
)


@main.command()
@_JSON_OPTION
@click.option(
    "--wide",
    is_flag=True,
    help="Add the Base Value, P&L % and Weight columns.",
)
@click.pass_context
def show(ctx: click.Context, as_json: bool, wide: bool) -> None:
    """Print a snapshot of portfolio positions with current prices to stdout."""
    stores: list[PortfolioStore] = ctx.obj["stores"]
    portfolios = _load_portfolios(stores)

    if _is_empty(portfolios):
        if as_json:
            click.echo(to_json(show_data(portfolios, MarketSnapshot())))
        else:
            click.echo("Portfolio is empty.")
        return

    snap = build_market_snapshot(portfolios)
    if as_json:
        click.echo(to_json(show_data(portfolios, snap)))
        return

    for i, portfolio in enumerate(portfolios):
        if len(portfolios) > 1:
            label = portfolio.name or f"Portfolio {i + 1}"
            click.echo(f"\n{label} ({portfolio.base_currency})")
            click.echo("=" * len(f"{label} ({portfolio.base_currency})"))
        table = format_show_table(portfolio, snap, wide=wide)
        click.echo(table)
        if i < len(portfolios) - 1:
            click.echo()


@main.command()
@click.argument("symbol")
@_JSON_OPTION
def detail(symbol: str, as_json: bool) -> None:
    """Print detailed financial information for SYMBOL to stdout."""
    from stonks_cli.show_detail import format_detail
    from stonks_cli.stock_detail import StockDetailFetcher

    try:
        d = StockDetailFetcher().fetch_stock_detail(symbol)
    except Exception as exc:
        raise click.ClickException(
            f"Failed to fetch detail for {symbol.upper()}: {exc}"
        )
    if as_json:
        from stonks_cli.serialize import detail_data

        click.echo(to_json(detail_data(d)))
        return
    click.echo(format_detail(d))


@main.command()
@click.argument("symbol")
@click.option(
    "--count", default=10, show_default=True, help="Number of articles to fetch."
)
@_JSON_OPTION
def feed(symbol: str, count: int, as_json: bool) -> None:
    """Print the latest news articles for SYMBOL to stdout."""
    from stonks_cli.news_fetcher import NewsFetcher
    from stonks_cli.show_news import format_news

    try:
        items = NewsFetcher().fetch(symbol, limit=count)
    except Exception as exc:
        raise click.ClickException(f"Failed to fetch news for {symbol.upper()}: {exc}")
    if as_json:
        from stonks_cli.serialize import news_data

        click.echo(to_json(news_data(symbol, items)))
        return
    click.echo(format_news(symbol, items))


@main.command()
@click.pass_context
def doctor(ctx: click.Context) -> None:
    """Check portfolio file(s) and connectivity to market data APIs."""
    from stonks_cli.doctor import run_doctor

    stores: list[PortfolioStore] = ctx.obj["stores"]
    failures = run_doctor([s.path for s in stores])
    ctx.exit(min(failures, 1))


@main.command("list")
def list_portfolios() -> None:
    """List all portfolios in ~/.config/stonks/."""
    files = sorted(PORTFOLIO_CONFIG_DIR.glob("*.yaml"))
    if not files:
        click.echo("No portfolios found.")
        return
    for f in files:
        click.echo(f.stem)


# ---------------------------------------------------------------------------
# watchlist group
# ---------------------------------------------------------------------------


@main.group("watchlist")
def watchlist_group() -> None:
    """Manage symbols tracked for price only (subcommands: add, remove, list)."""


@watchlist_group.command("add")
@click.argument("symbol")
@click.option(
    "--asset-type",
    "asset_type",
    default=None,
    help="Asset class (e.g. 'crypto' to route pricing via CoinGecko).",
)
@click.option(
    "--external-id",
    "external_id",
    default=None,
    help="Provider-specific ID for unambiguous lookup (e.g. CoinGecko coin ID).",
)
@click.pass_context
def watchlist_add(
    ctx: click.Context,
    symbol: str,
    asset_type: str | None,
    external_id: str | None,
) -> None:
    """Add SYMBOL to the watchlist."""
    store = _mutable_store(ctx)
    _load_mutate_save(store, lambda p: p.add_watch(symbol, asset_type, external_id))
    click.echo(f"Added {symbol.upper()} to the watchlist")


@watchlist_group.command("remove")
@click.argument("symbol")
@click.pass_context
def watchlist_remove(ctx: click.Context, symbol: str) -> None:
    """Remove SYMBOL from the watchlist."""
    store = _mutable_store(ctx)
    _load_mutate_save(store, lambda p: p.remove_watch(symbol))
    click.echo(f"Removed {symbol.upper()} from the watchlist")


@watchlist_group.command("list")
@click.pass_context
def watchlist_list(ctx: click.Context) -> None:
    """Print the watchlist symbols to stdout."""
    stores: list[PortfolioStore] = ctx.obj["stores"]
    try:
        portfolios = _load_portfolios(stores)
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc

    for i, portfolio in enumerate(portfolios):
        if len(portfolios) > 1:
            label = portfolio.name or f"Portfolio {i + 1}"
            if i:
                click.echo()
            click.echo(label)
            click.echo("=" * len(label))
        if not portfolio.watchlist:
            click.echo("Watchlist is empty.")
            continue
        for item in portfolio.watchlist:
            extras = [x for x in (item.asset_type, item.external_id) if x]
            suffix = f"  ({', '.join(extras)})" if extras else ""
            click.echo(f"{item.symbol}{suffix}")


# ---------------------------------------------------------------------------
# set group
# ---------------------------------------------------------------------------


@main.group("set")
def set_group() -> None:
    """Change portfolio settings (subcommands: name, base-currency)."""


@set_group.command("name")
@click.argument("name", required=False)
@click.option("--clear", is_flag=True, help="Remove the portfolio name.")
@click.pass_context
def set_name(ctx: click.Context, name: str | None, clear: bool) -> None:
    """Set the display NAME shown for the portfolio in the dashboard."""
    if clear == bool(name):
        raise click.UsageError("Provide either NAME or --clear, not both.")
    store = _mutable_store(ctx)
    _load_mutate_save(store, lambda p: p.set_name(None if clear else name))
    if clear:
        click.echo("Cleared portfolio name")
    else:
        click.echo(f"Set portfolio name to '{name}'")


@set_group.command("base-currency")
@click.argument("currency")
@click.pass_context
def set_base_currency(ctx: click.Context, currency: str) -> None:
    """Set the base CURRENCY used for the portfolio total (e.g. EUR)."""
    store = _mutable_store(ctx)
    portfolio = _load_mutate_save(store, lambda p: p.set_base_currency(currency))
    click.echo(f"Set base currency to {portfolio.base_currency}")


# ---------------------------------------------------------------------------
# import group
# ---------------------------------------------------------------------------


@main.group("import")
def import_group() -> None:
    """Import portfolio data from external sources."""


@import_group.command("ibkr")
@click.argument(
    "csv_file", type=click.Path(exists=True, dir_okay=False, path_type=Path)
)
@click.pass_context
def import_ibkr(ctx: click.Context, csv_file: Path) -> None:
    """Import positions from an Interactive Brokers Flex Query CSV export.

    CSV_FILE is the path to the IBKR Flex Query CSV file.

    Use the global -p option to choose a target portfolio:

    \b
        stonks -p work import ibkr positions.csv

    If the target portfolio already contains positions you will be asked to
    confirm before they are replaced.
    """
    from stonks_cli.ibkr_importer import IBKRImportError, IBKRPosition, parse_ibkr_csv
    from stonks_cli.models import Position

    store = _mutable_store(ctx)

    # Parse CSV ---------------------------------------------------------------
    try:
        ibkr_positions: list[IBKRPosition] = parse_ibkr_csv(csv_file)
    except IBKRImportError as exc:
        raise click.ClickException(str(exc)) from exc

    if not ibkr_positions:
        raise click.ClickException(
            "No valid equity positions found in the CSV.\n"
            "Check that the file contains rows with a positive Position quantity\n"
            "and an AssetClass of STK (or no AssetClass column at all)."
        )

    # Confirm replacement if portfolio already has positions ------------------
    portfolio = store.load()
    if portfolio.positions:
        n = len(portfolio.positions)
        click.echo(f"Portfolio '{store.path}' already contains {n} position(s).")
        click.confirm(
            "Replace all existing positions with the imported data?",
            abort=True,
        )

    portfolio.positions.clear()

    # Import positions --------------------------------------------------------
    # The same symbol can appear more than once (several accounts, several
    # lots).  Merge those rows into one position with a weighted average
    # cost; Portfolio rejects duplicate symbols, so appending them as-is
    # would write a file that can no longer be loaded.
    skipped: list[str] = []
    merged: list[str] = []
    for pos in ibkr_positions:
        existing = portfolio.get_position(pos.symbol)
        try:
            if existing is None:
                portfolio.positions.append(
                    Position(
                        symbol=pos.symbol,
                        quantity=pos.quantity,
                        avg_cost=pos.avg_price,
                        currency=pos.currency,
                    )
                )
            elif existing.currency != pos.currency.upper():
                raise ValueError(
                    f"currency {pos.currency} differs from the "
                    f"{existing.currency} row already imported"
                )
            else:
                portfolio.add_position(pos.symbol, pos.quantity, pos.avg_price)
                merged.append(pos.symbol.upper())
        except ValueError as exc:
            skipped.append(f"{pos.symbol}: {exc}")

    try:
        store.save(portfolio)
    except PortfolioConflictError as exc:
        raise click.ClickException(str(exc)) from exc

    imported = len(portfolio.positions)
    click.echo(f"+ Imported {imported} position(s) from Interactive Brokers export")
    if merged:
        names = ", ".join(sorted(set(merged)))
        click.echo(f"  Merged duplicate rows for: {names}")
    if skipped:
        click.echo(f"  Skipped {len(skipped)} row(s):")
        for msg in skipped:
            click.echo(f"    - {msg}")


if __name__ == "__main__":
    main()
