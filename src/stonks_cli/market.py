"""Shared market-data pipeline used by both the TUI and the show command."""

import logging
from dataclasses import dataclass, field

import httpx

from stonks_cli.bond_fetcher import SOURCE_LABEL, BondPriceFetcher, BondQuote
from stonks_cli.bonds import BondInfo
from stonks_cli.crypto_fetcher import CryptoFetcher
from stonks_cli.exchanges import quote_price_divisor
from stonks_cli.fetcher import PriceFetcher, QuoteInfo
from stonks_cli.market_session import Session
from stonks_cli.models import Portfolio, daily_change_abs, daily_change_pct

logger = logging.getLogger(__name__)

# Exchange-column label for a bond that no source could price.
UNPRICED_BOND_LABEL = "Bond"


@dataclass(frozen=True)
class Quote:
    """Market data for one symbol, as of one snapshot.

    Attributes:
        price: Last price in the major currency unit; None when no source
            priced the symbol.
        prev_close: Previous close in the same unit as *price*.
        session: The :class:`Session` the price comes from.
        exchange: Exchange code from yfinance, or the bond-source label.
        bond: Source and as-of date of a bond price.
    """

    price: float | None = None
    prev_close: float | None = None
    session: str = Session.REGULAR
    exchange: str | None = None
    bond: BondQuote | None = None

    def change_abs(self) -> float | None:
        """Return today's change in price units, or None."""
        return daily_change_abs(self.price, self.prev_close, self.session)

    def change_pct(self) -> float | None:
        """Return today's change in percent, or None."""
        if self.price is None:
            return None
        return daily_change_pct(self.price, self.prev_close, self.session)


# Returned for a symbol the snapshot knows nothing about.
NO_QUOTE = Quote()


@dataclass
class MarketSnapshot:
    """All market data needed to render a portfolio view."""

    quotes: dict[str, Quote] = field(default_factory=dict)
    # Keyed by base currency, then by position currency.
    forex_rates: dict[str, dict[str, float]] = field(default_factory=dict)

    @classmethod
    def from_maps(
        cls,
        prices: dict[str, float] | None = None,
        sessions: dict[str, str] | None = None,
        prev_closes: dict[str, float] | None = None,
        exchange_codes: dict[str, str] | None = None,
        bond_quotes: dict[str, BondQuote] | None = None,
        forex_rates: dict[str, dict[str, float]] | None = None,
    ) -> "MarketSnapshot":
        """Build a snapshot from per-field maps keyed by symbol."""
        prices = prices or {}
        sessions = sessions or {}
        prev_closes = prev_closes or {}
        exchange_codes = exchange_codes or {}
        bond_quotes = bond_quotes or {}
        symbols = (
            prices.keys()
            | sessions.keys()
            | prev_closes.keys()
            | exchange_codes.keys()
            | bond_quotes.keys()
        )
        quotes = {
            sym: Quote(
                price=prices.get(sym),
                prev_close=prev_closes.get(sym),
                session=sessions.get(sym, Session.REGULAR),
                exchange=exchange_codes.get(sym),
                bond=bond_quotes.get(sym),
            )
            for sym in symbols
        }
        return cls(quotes=quotes, forex_rates=forex_rates or {})

    def quote(self, symbol: str) -> Quote:
        """Return the quote for *symbol*, or an empty one."""
        return self.quotes.get(symbol, NO_QUOTE)

    def rates(self, base_currency: str) -> dict[str, float]:
        """Return forex rates into *base_currency*, keyed by currency."""
        return self.forex_rates.get(base_currency, {})

    @property
    def has_prices(self) -> bool:
        """Return True when at least one symbol has a price."""
        return any(q.price is not None for q in self.quotes.values())


@dataclass
class _Fields:
    """Per-field maps filled while fetching, turned into quotes at the end."""

    prices: dict[str, float] = field(default_factory=dict)
    sessions: dict[str, str] = field(default_factory=dict)
    exchange_codes: dict[str, str] = field(default_factory=dict)
    prev_closes: dict[str, float] = field(default_factory=dict)
    bond_quotes: dict[str, BondQuote] = field(default_factory=dict)


def _collect_bonds(portfolios: list[Portfolio]) -> dict[str, BondInfo]:
    """Return bond terms keyed by symbol; the first portfolio listing it wins."""
    bonds: dict[str, BondInfo] = {}
    for portfolio in portfolios:
        for pos in portfolio.positions:
            if pos.bond is not None and pos.symbol not in bonds:
                bonds[pos.symbol] = pos.bond
    return bonds


def _apply_bond_quotes(fields: _Fields, quotes: dict[str, BondQuote]) -> None:
    for symbol, quote in quotes.items():
        fields.prices[symbol] = quote.price
        # End-of-day data: no live session, so no badge and no STALE flag.
        fields.sessions[symbol] = Session.REGULAR
        if quote.prev_close is not None:
            fields.prev_closes[symbol] = quote.prev_close
        fields.exchange_codes[symbol] = SOURCE_LABEL[quote.source]
        fields.bond_quotes[symbol] = quote


def _collect_asset_symbols(
    portfolios: list[Portfolio],
) -> tuple[dict[str, str | None], dict[str, str]]:
    """Return per-symbol asset-type and external-id maps across all portfolios."""
    asset_types: dict[str, str | None] = {}
    external_ids: dict[str, str] = {}
    for portfolio in portfolios:
        for item in portfolio.positions + portfolio.watchlist:
            asset_types[item.symbol] = item.asset_type
            if item.external_id:
                external_ids[item.symbol] = item.external_id
    return asset_types, external_ids


def _fetch_equity_data(
    fetcher: PriceFetcher,
    equity_symbols: list[str],
) -> tuple[dict[str, float], dict[str, str], dict[str, float]]:
    """Return prices, sessions, and previous closes for equity symbols."""
    equity = fetcher.fetch_best_equity_prices(equity_symbols)
    prices = {sym: price for sym, (price, _) in equity.items()}
    sessions = {sym: sess for sym, (_, sess) in equity.items()}
    prev_closes = fetcher.fetch_previous_closes(equity_symbols)
    return prices, sessions, prev_closes


def _fetch_crypto_data(
    fetcher: PriceFetcher,
    crypto_symbols: list[str],
    external_ids: dict[str, str],
) -> tuple[dict[str, float], dict[str, str], dict[str, float]]:
    """Return prices, sessions, and previous closes for crypto symbols.

    Tries CoinGecko first.  Any symbol CoinGecko could not price -- whether
    the request raised, was swallowed and logged inside ``CryptoFetcher``
    (rate limit, unknown coin), or simply came back empty -- is then looked
    up on yfinance, which lists the major ``BASE-USD`` pairs.  The fallback
    is per symbol, so one failing coin never hides the others.
    """
    prices: dict[str, float] = {}
    prev_closes: dict[str, float] = {}
    try:
        prices, prev_closes = CryptoFetcher().fetch_prices_and_changes(
            crypto_symbols, external_ids=external_ids
        )
    except (httpx.HTTPStatusError, httpx.RequestError) as exc:
        logger.warning("CoinGecko fetch failed (%s); trying yfinance.", exc)
    except Exception as exc:  # noqa: BLE001
        logger.error("Unexpected error during CoinGecko fetch: %s", exc, exc_info=True)

    missing = [sym for sym in crypto_symbols if sym not in prices]
    if missing:
        logger.info("No CoinGecko price for %s; trying yfinance.", ", ".join(missing))
        yf_prices = fetcher.fetch_prices(missing)
        prices.update(yf_prices)
        found = [sym for sym in missing if sym in yf_prices]
        if found:
            prev_closes.update(fetcher.fetch_previous_closes(found))

    sessions: dict[str, str] = {sym: Session.REGULAR for sym in prices}
    return prices, sessions, prev_closes


def _apply_quote_info(fields: _Fields, quote_info: dict[str, QuoteInfo]) -> None:
    """Record exchange codes and convert minor-unit quotes to the major unit.

    LSE tickers are quoted in pence, Johannesburg in cents and Tel Aviv in
    agorot.  Positions and cost bases are kept in pounds, rand and shekels,
    so prices and previous closes for those tickers are divided by 100 here,
    before any valuation happens.
    """
    for symbol, info in quote_info.items():
        if info.exchange:
            fields.exchange_codes[symbol] = info.exchange
        divisor = quote_price_divisor(info.currency)
        if divisor == 1.0:
            continue
        logger.debug(
            "Scaling %s from %s to major unit (/%g)", symbol, info.currency, divisor
        )
        if symbol in fields.prices:
            fields.prices[symbol] /= divisor
        if symbol in fields.prev_closes:
            fields.prev_closes[symbol] /= divisor


def _fetch_forex_data(
    fetcher: PriceFetcher,
    portfolios: list[Portfolio],
) -> dict[str, dict[str, float]]:
    """Return forex rates keyed by base currency, then by position currency."""
    all_currencies = list(
        {p.currency for portfolio in portfolios for p in portfolio.positions}
        | {c.currency for portfolio in portfolios for c in portfolio.cash}
    )
    return {
        base: fetcher.fetch_forex_rates(all_currencies, base=base)
        for base in {p.base_currency for p in portfolios}
    }


def build_market_snapshot(portfolios: list[Portfolio]) -> MarketSnapshot:
    """Fetch all market data required to display the given portfolios.

    Equity prices are sourced from yfinance (3-tier: extended -> daily batch
    -> individual).  Crypto prices are sourced from CoinGecko with a yfinance
    fallback.  Bond prices come from :class:`BondPriceFetcher` (manual price,
    Treasury FedInvest, or a yield-curve model).  Sessions for batch/single
    fallbacks are derived via ``current_session()`` rather than being
    hardcoded.
    """
    fetcher = PriceFetcher()
    fields = _Fields()

    bonds = _collect_bonds(portfolios)
    asset_types, external_ids = _collect_asset_symbols(portfolios)
    all_symbols = [s for s in asset_types if s not in bonds]
    crypto_symbols = [s for s in all_symbols if asset_types.get(s) == "crypto"]
    equity_symbols = [s for s in all_symbols if s not in crypto_symbols]

    eq_prices, eq_sessions, eq_prev = _fetch_equity_data(fetcher, equity_symbols)
    fields.prices.update(eq_prices)
    fields.sessions.update(eq_sessions)
    fields.prev_closes.update(eq_prev)

    _apply_quote_info(fields, fetcher.fetch_quote_info(all_symbols))

    if bonds:
        _apply_bond_quotes(fields, BondPriceFetcher().fetch_quotes(bonds))
        for symbol in bonds:
            fields.exchange_codes.setdefault(symbol, UNPRICED_BOND_LABEL)

    if crypto_symbols:
        cr_prices, cr_sessions, cr_prev = _fetch_crypto_data(
            fetcher, crypto_symbols, external_ids
        )
        fields.prices.update(cr_prices)
        fields.sessions.update(cr_sessions)
        fields.prev_closes.update(cr_prev)

    return MarketSnapshot.from_maps(
        prices=fields.prices,
        sessions=fields.sessions,
        prev_closes=fields.prev_closes,
        exchange_codes=fields.exchange_codes,
        bond_quotes=fields.bond_quotes,
        forex_rates=_fetch_forex_data(fetcher, portfolios),
    )
