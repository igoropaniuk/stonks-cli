"""Shared market-data pipeline used by both the TUI and the show command."""

import logging
from dataclasses import dataclass, field

from stonks_cli.bond_fetcher import BondPriceFetcher
from stonks_cli.bonds import BondInfo
from stonks_cli.crypto_fetcher import CryptoFetcher
from stonks_cli.fetcher import PriceFetcher
from stonks_cli.market_session import Session
from stonks_cli.models import Portfolio
from stonks_cli.quote import NO_QUOTE, Quote
from stonks_cli.quote_sources import (
    BondQuotes,
    CoinGeckoQuotes,
    YahooQuotes,
    fetch_quotes,
)

logger = logging.getLogger(__name__)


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
        forex_rates: dict[str, dict[str, float]] | None = None,
    ) -> "MarketSnapshot":
        """Build a snapshot from per-field maps keyed by symbol."""
        prices = prices or {}
        sessions = sessions or {}
        prev_closes = prev_closes or {}
        exchange_codes = exchange_codes or {}
        symbols = (
            prices.keys() | sessions.keys() | prev_closes.keys() | exchange_codes.keys()
        )
        quotes = {
            sym: Quote(
                price=prices.get(sym),
                prev_close=prev_closes.get(sym),
                session=sessions.get(sym, Session.REGULAR),
                exchange=exchange_codes.get(sym),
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


def _collect_bonds(portfolios: list[Portfolio]) -> dict[str, BondInfo]:
    """Return bond terms keyed by symbol; the first portfolio listing it wins."""
    bonds: dict[str, BondInfo] = {}
    for portfolio in portfolios:
        for pos in portfolio.positions:
            if pos.bond is not None and pos.symbol not in bonds:
                bonds[pos.symbol] = pos.bond
    return bonds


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

    Each asset type has a chain of :mod:`~stonks_cli.quote_sources`, tried
    in order per symbol: stocks come from yfinance (extended hours, then
    the daily batch, then one symbol at a time), crypto from CoinGecko and
    then yfinance, and bonds from :class:`BondPriceFetcher` (manual price,
    Treasury FedInvest, or a yield-curve model).
    """
    fetcher = PriceFetcher()
    bonds = _collect_bonds(portfolios)
    asset_types, external_ids = _collect_asset_symbols(portfolios)
    all_symbols = [s for s in asset_types if s not in bonds]
    crypto_symbols = [s for s in all_symbols if asset_types.get(s) == "crypto"]
    equity_symbols = [s for s in all_symbols if s not in crypto_symbols]

    quotes = fetch_quotes(equity_symbols, [YahooQuotes(fetcher)])
    if crypto_symbols:
        quotes.update(
            fetch_quotes(
                crypto_symbols,
                [
                    CoinGeckoQuotes(CryptoFetcher(), external_ids),
                    YahooQuotes(fetcher, extended_hours=False),
                ],
            )
        )
    if bonds:
        # A bond that no source could price gets no quote at all.
        quotes.update(
            fetch_quotes(list(bonds), [BondQuotes(BondPriceFetcher(), bonds)])
        )
    return MarketSnapshot(
        quotes=quotes, forex_rates=_fetch_forex_data(fetcher, portfolios)
    )
