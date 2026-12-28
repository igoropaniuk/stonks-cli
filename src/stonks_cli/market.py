"""Shared market-data pipeline used by both the TUI and the show command."""

import logging
from dataclasses import dataclass, field

from stonks_cli.bond_fetcher import BondPriceFetcher
from stonks_cli.crypto_fetcher import CryptoFetcher
from stonks_cli.fetcher import PriceFetcher
from stonks_cli.holdings import Holdings, classify_portfolios
from stonks_cli.models import Portfolio
from stonks_cli.quote import NO_QUOTE, Quote
from stonks_cli.quote_sources import (
    BondQuotes,
    CoinGeckoQuotes,
    QuoteSource,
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


def crypto_sources(fetcher: PriceFetcher, held: Holdings) -> list[QuoteSource]:
    """Return the sources tried for crypto, in order: CoinGecko, then Yahoo."""
    return [
        CoinGeckoQuotes(CryptoFetcher(), held.external_ids),
        YahooQuotes(fetcher, extended_hours=False),
    ]


def build_market_snapshot(portfolios: list[Portfolio]) -> MarketSnapshot:
    """Fetch all market data required to display the given portfolios.

    Each asset type has a chain of :mod:`~stonks_cli.quote_sources`, tried
    in order per symbol: stocks come from yfinance (extended hours, then
    the daily batch, then one symbol at a time), crypto from CoinGecko and
    then yfinance, and bonds from :class:`BondPriceFetcher` (manual price,
    Treasury FedInvest, or a yield-curve model).
    """
    fetcher = PriceFetcher()
    held = classify_portfolios(portfolios)

    quotes = fetch_quotes(held.equities, [YahooQuotes(fetcher)])
    if held.crypto:
        quotes.update(fetch_quotes(held.crypto, crypto_sources(fetcher, held)))
    if held.bonds:
        # A bond that no source could price gets no quote at all.
        quotes.update(
            fetch_quotes(list(held.bonds), [BondQuotes(BondPriceFetcher(), held.bonds)])
        )
    return MarketSnapshot(
        quotes=quotes, forex_rates=_fetch_forex_data(fetcher, portfolios)
    )
