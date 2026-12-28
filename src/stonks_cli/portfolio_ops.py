"""Portfolio edits shared by the CLI and the dashboard.

The model checks every value; this module adds what needs knowledge of
the data sources: a symbol like ``BTC-USD`` is tagged crypto, and a coin
without an explicit CoinGecko ID gets one from the bundled coin map.
"""

from stonks_cli import asset_types
from stonks_cli.bonds import BondInfo
from stonks_cli.crypto_fetcher import resolve_coin_id
from stonks_cli.exchanges import is_crypto_symbol
from stonks_cli.models import Portfolio, Position, WatchlistItem


def _tags(
    symbol: str, asset_type: str | None, external_id: str | None
) -> tuple[str | None, str | None]:
    """Return the asset type and ID to store for a newly added *symbol*."""
    kind = asset_types.normalize(asset_type)
    if kind is None and is_crypto_symbol(symbol):
        kind = asset_types.CRYPTO
    if kind == asset_types.CRYPTO:
        external_id = external_id or resolve_coin_id(symbol)
    return kind, external_id or None


def add_position(
    portfolio: Portfolio,
    symbol: str,
    quantity: int | float,
    avg_cost: float,
    *,
    currency: str | None = None,
    asset_type: str | None = None,
    external_id: str | None = None,
    bond: BondInfo | None = None,
) -> Position:
    """Add a lot to *portfolio*, tagging a new crypto position; see
    :meth:`Portfolio.add_position`.  Raises ValueError on a bad value."""
    if bond is None and portfolio.get_position(symbol) is None:
        asset_type, external_id = _tags(symbol, asset_type, external_id)
    return portfolio.add_position(
        symbol,
        quantity,
        avg_cost,
        currency=currency,
        asset_type=asset_type,
        external_id=external_id,
        bond=bond,
    )


def add_watch(
    portfolio: Portfolio,
    symbol: str,
    asset_type: str | None = None,
    external_id: str | None = None,
) -> WatchlistItem:
    """Add *symbol* to the watchlist, tagged like a new position.

    Raises:
        ValueError: If the symbol is blank or already watched.
    """
    asset_type, external_id = _tags(symbol, asset_type, external_id)
    return portfolio.add_watch(symbol, asset_type, external_id)
