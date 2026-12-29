"""Price sources behind one interface: Yahoo, CoinGecko and the bond fetcher.

Each source turns a list of symbols into :class:`~stonks_cli.quote.Quote`
objects.  :func:`fetch_quotes` asks a chain of sources in order: a symbol
the first one cannot price goes to the next, so crypto can fall back from
CoinGecko to Yahoo one coin at a time.  Every quote passes the same price
check on the way out: a zero, NaN or infinite price is no price.
"""

import dataclasses
import logging
from typing import Protocol

import httpx

from stonks_cli.bond_fetcher import BondPriceFetcher
from stonks_cli.bonds import BondInfo
from stonks_cli.crypto_fetcher import CryptoFetcher
from stonks_cli.exchanges import quote_price_divisor
from stonks_cli.fetcher import PriceFetcher
from stonks_cli.market_session import Session
from stonks_cli.quote import Quote, valid_price

logger = logging.getLogger(__name__)


class QuoteSource(Protocol):
    """Anything that can price a list of symbols."""

    #: Short name for log messages, e.g. ``"CoinGecko"``.
    name: str

    def fetch_quotes(self, symbols: list[str]) -> dict[str, Quote]:
        """Return a quote per symbol it could find; omit the rest.

        Must not raise for an unreachable service: log and return what it
        has, so the next source in the chain gets the remaining symbols.
        """
        ...


class YahooQuotes:
    """Stocks, ETFs, funds, and the crypto pairs Yahoo lists.

    Args:
        fetcher: The yfinance-backed fetcher.
        extended_hours: Prefer pre- and post-market prices (stocks).  Off
            for crypto, which trades around the clock and is always quoted
            as the regular session.
    """

    name = "yfinance"

    def __init__(self, fetcher: PriceFetcher, *, extended_hours: bool = True) -> None:
        self._fetcher = fetcher
        self._extended_hours = extended_hours

    def fetch_quotes(self, symbols: list[str]) -> dict[str, Quote]:
        if not symbols:
            return {}
        if self._extended_hours:
            best = self._fetcher.fetch_best_equity_prices(symbols)
            prices = {sym: price for sym, (price, _) in best.items()}
            sessions = {sym: session for sym, (_, session) in best.items()}
            prev_closes = self._fetcher.fetch_previous_closes(symbols)
        else:
            prices = self._fetcher.fetch_prices(symbols)
            sessions = {sym: Session.REGULAR for sym in prices}
            found = [sym for sym in symbols if sym in prices]
            prev_closes = self._fetcher.fetch_previous_closes(found) if found else {}
        info = self._fetcher.fetch_quote_info(symbols)

        quotes: dict[str, Quote] = {}
        for sym in symbols:
            price, prev = prices.get(sym), prev_closes.get(sym)
            exchange = info[sym].exchange if sym in info else None
            if price is None and prev is None and exchange is None:
                continue
            # LSE tickers are quoted in pence, Johannesburg in cents and Tel
            # Aviv in agorot; positions are kept in the major unit.
            divisor = quote_price_divisor(info[sym].currency) if sym in info else 1.0
            if divisor != 1.0:
                logger.debug(
                    "Scaling %s from %s to major unit (/%g)",
                    sym,
                    info[sym].currency,
                    divisor,
                )
                price = price / divisor if price is not None else None
                prev = prev / divisor if prev is not None else None
            quotes[sym] = Quote(
                price=price,
                prev_close=prev,
                session=sessions.get(sym, Session.REGULAR),
                exchange=exchange,
            )
        return quotes


class CoinGeckoQuotes:
    """Crypto from CoinGecko, with coin IDs from the portfolio files."""

    name = "CoinGecko"

    def __init__(self, fetcher: CryptoFetcher, external_ids: dict[str, str]) -> None:
        self._fetcher = fetcher
        self._external_ids = external_ids

    def fetch_quotes(self, symbols: list[str]) -> dict[str, Quote]:
        if not symbols:
            return {}
        try:
            prices, prev_closes = self._fetcher.fetch_prices_and_changes(
                symbols, external_ids=self._external_ids
            )
        except (httpx.HTTPStatusError, httpx.RequestError) as exc:
            logger.warning("CoinGecko fetch failed (%s); trying yfinance.", exc)
            return {}
        except Exception as exc:  # noqa: BLE001
            logger.error(
                "Unexpected error during CoinGecko fetch: %s", exc, exc_info=True
            )
            return {}
        return {
            sym: Quote(price=price, prev_close=prev_closes.get(sym))
            for sym, price in prices.items()
        }


class BondQuotes:
    """Bonds: a manual price, Treasury FedInvest, or the yield-curve model."""

    name = "bonds"

    def __init__(self, fetcher: BondPriceFetcher, bonds: dict[str, BondInfo]) -> None:
        self._fetcher = fetcher
        self._bonds = bonds

    def fetch_quotes(self, symbols: list[str]) -> dict[str, Quote]:
        wanted = {sym: self._bonds[sym] for sym in symbols if sym in self._bonds}
        if not wanted:
            return {}
        # A BondQuote always carries a price, so one whose price is unusable
        # (a manual price of .inf, say) is dropped: the bond then reads as
        # unpriced instead of as a quote without a price.
        return {
            sym: quote
            for sym, quote in self._fetcher.fetch_quotes(wanted).items()
            if valid_price(quote.price) is not None
        }


def _checked(quote: Quote) -> Quote:
    """Return *quote* with an unusable price or previous close cleared."""
    price, prev = valid_price(quote.price), valid_price(quote.prev_close)
    if price == quote.price and prev == quote.prev_close:
        return quote
    return dataclasses.replace(quote, price=price, prev_close=prev)


def fetch_quotes(symbols: list[str], sources: list[QuoteSource]) -> dict[str, Quote]:
    """Price *symbols* from *sources*, trying each in order for what is left.

    A symbol keeps the first quote with a usable price.  When no source
    prices it, it keeps the first partial quote (an exchange code without
    a price, say), or none at all.
    """
    quotes: dict[str, Quote] = {}
    partial: dict[str, Quote] = {}
    pending = list(symbols)
    for i, source in enumerate(sources):
        if not pending:
            break
        for sym, quote in source.fetch_quotes(pending).items():
            if sym not in pending:
                continue
            quote = _checked(quote)
            if quote.price is not None:
                quotes[sym] = quote
            else:
                partial.setdefault(sym, quote)
        pending = [sym for sym in pending if sym not in quotes]
        if pending and i + 1 < len(sources):
            logger.info(
                "No %s price for %s; trying %s.",
                source.name,
                ", ".join(pending),
                sources[i + 1].name,
            )
    for sym in pending:
        if sym in partial:
            quotes[sym] = partial[sym]
    return quotes
