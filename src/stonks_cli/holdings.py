"""Sort a portfolio's symbols into the asset classes that are priced apart.

The one place that decides whether a symbol is a bond, a coin or an
equity, so the dashboard, ``show`` and ``doctor`` always agree.
"""

from collections.abc import Iterable
from dataclasses import dataclass, field
from enum import Enum

from stonks_cli.bonds import BondInfo
from stonks_cli.exchanges import is_crypto_symbol
from stonks_cli.models import Portfolio, Position, WatchlistItem


class AssetClass(str, Enum):
    """How a symbol is priced."""

    EQUITY = "equity"
    CRYPTO = "crypto"
    BOND = "bond"


def asset_class(item: Position | WatchlistItem) -> AssetClass:
    """Return how *item* is priced: bond terms, then crypto, else equity.

    An explicit asset type decides crypto; without one, a ``BASE-QUOTE``
    symbol such as ``BTC-USD`` is crypto (see :func:`is_crypto_symbol`).
    """
    if isinstance(item, Position) and item.bond is not None:
        return AssetClass.BOND
    if is_crypto_symbol(item.symbol, item.asset_type):
        return AssetClass.CRYPTO
    return AssetClass.EQUITY


@dataclass
class Holdings:
    """Unique symbols by asset class, in first-seen order."""

    equities: list[str] = field(default_factory=list)
    crypto: list[str] = field(default_factory=list)
    bonds: dict[str, BondInfo] = field(default_factory=dict)
    #: Provider IDs (CoinGecko coin IDs) by symbol.
    external_ids: dict[str, str] = field(default_factory=dict)

    @property
    def priced_by_market(self) -> list[str]:
        """Equities and crypto: the symbols with market quotes and news."""
        return self.equities + self.crypto


def classify(items: Iterable[Position | WatchlistItem]) -> Holdings:
    """Sort *items* by asset class; the first occurrence of a symbol wins.

    A symbol held as a bond anywhere in *items* is a bond, whatever comes
    first: a watchlist entry carries no bond terms, so it must not turn a
    held bond into a stock priced by Yahoo.
    """
    items = list(items)
    holdings = Holdings()
    for item in items:
        if isinstance(item, Position) and item.bond is not None:
            holdings.bonds.setdefault(item.symbol, item.bond)
            if item.external_id:
                holdings.external_ids.setdefault(item.symbol, item.external_id)
    seen: set[str] = set(holdings.bonds)
    for item in items:
        if item.symbol in seen:
            continue
        seen.add(item.symbol)
        if asset_class(item) is AssetClass.CRYPTO:
            holdings.crypto.append(item.symbol)
        else:
            holdings.equities.append(item.symbol)
        if item.external_id:
            holdings.external_ids[item.symbol] = item.external_id
    return holdings


def classify_portfolios(portfolios: Iterable[Portfolio]) -> Holdings:
    """Sort every position and watchlist item across *portfolios*."""
    return classify(item for p in portfolios for item in p.all_items())
