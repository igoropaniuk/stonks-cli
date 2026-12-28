"""Pure portfolio mutation helpers used by the TUI action flows."""

import logging

from stonks_cli import portfolio_ops
from stonks_cli.bonds import BondInfo
from stonks_cli.dto import BondFields, CashResult, EquityResult, WatchResult
from stonks_cli.models import CashPosition, Portfolio, Position, WatchlistItem
from stonks_cli.portfolio_table import RowKind

logger = logging.getLogger(__name__)


def _bond_info(fields: BondFields | None) -> BondInfo | None:
    """Convert form bond fields to :class:`BondInfo` (raises ValueError)."""
    if fields is None:
        return None
    return BondInfo(
        maturity=fields["maturity"],
        coupon=fields["coupon"],
        face_value=fields["face_value"],
        frequency=fields["frequency"],
        cusip=fields["cusip"],
        price=fields["price"],
    )


def add_equity(result: EquityResult, portfolio: Portfolio) -> str | None:
    """Apply an add-equity form result to *portfolio*; return an error or None."""
    try:
        portfolio_ops.add_position(
            portfolio,
            result["symbol"],
            result["qty"],
            result["avg_cost"],
            currency=result["currency"],
            asset_type=result.get("asset_type"),
            external_id=result.get("external_id"),
            bond=_bond_info(result.get("bond")),
        )
    except ValueError as exc:
        logger.warning("Failed to add equity %s: %s", result["symbol"], exc)
        return str(exc)
    return None


def add_cash(result: CashResult, portfolio: Portfolio) -> str | None:
    """Apply an add-cash form result to *portfolio*; return an error or None."""
    try:
        portfolio.add_cash(result["currency"], result["amount"])
    except ValueError as exc:
        logger.warning(
            "Failed to add cash %s %.2f: %s",
            result["currency"],
            result["amount"],
            exc,
        )
        return str(exc)
    return None


def add_watch(result: WatchResult, portfolio: Portfolio) -> str | None:
    """Apply an add-watch form result to *portfolio*; return an error or None."""
    try:
        portfolio_ops.add_watch(
            portfolio,
            result["symbol"],
            asset_type=result.get("asset_type"),
            external_id=result.get("external_id"),
        )
    except ValueError as exc:
        logger.warning("Failed to add watch item %s: %s", result["symbol"], exc)
        return str(exc)
    return None


def edit_cash(
    portfolio: Portfolio,
    cash_pos: CashPosition,
    result: CashResult,
) -> str | None:
    """Edit an existing cash position; return an error or None."""
    new_currency = result["currency"]
    if (
        new_currency != cash_pos.currency
        and portfolio.get_cash(new_currency) is not None
    ):
        return f"A {new_currency} cash position already exists"
    try:
        cash_pos.update(new_currency, result["amount"])
    except ValueError as exc:
        logger.warning("Failed to edit cash position: %s", exc)
        return str(exc)
    return None


def edit_watch(
    portfolio: Portfolio,
    old_item: WatchlistItem,
    result: WatchResult,
) -> str | None:
    """Edit a watchlist item; return an error or None."""
    new_symbol = result["symbol"]
    if new_symbol != old_item.symbol and portfolio.get_watch(new_symbol) is not None:
        return f"{new_symbol} is already in the watchlist"
    try:
        old_item.update(new_symbol, result.get("asset_type"), result.get("external_id"))
    except ValueError as exc:
        logger.warning("Failed to edit watch item %s: %s", new_symbol, exc)
        return str(exc)
    return None


def edit_position(
    portfolio: Portfolio,
    pos: Position,
    result: EquityResult,
) -> str | None:
    """Edit an existing position; return an error or None."""
    new_symbol = result["symbol"]
    if new_symbol != pos.symbol and portfolio.get_position(new_symbol):
        return f"{new_symbol} already exists in this portfolio"
    try:
        pos.update(
            new_symbol,
            result["qty"],
            result["avg_cost"],
            result["currency"],
            result.get("asset_type"),
            result.get("external_id"),
            bond=_bond_info(result.get("bond")),
        )
    except ValueError as exc:
        logger.warning("Failed to edit position %s: %s", new_symbol, exc)
        return str(exc)
    return None


def remove_selected_item(portfolio: Portfolio, kind: RowKind, identifier: str) -> None:
    """Remove the selected item from *portfolio* when it still exists."""
    _REMOVE_HANDLERS[kind](portfolio, identifier)


def _remove_cash_item(portfolio: Portfolio, identifier: str) -> None:
    cash_pos = portfolio.get_cash(identifier)
    if cash_pos:
        portfolio.remove_cash(cash_pos.currency, cash_pos.amount)


def _remove_watch_item(portfolio: Portfolio, identifier: str) -> None:
    if portfolio.get_watch(identifier):
        portfolio.remove_watch(identifier)


def _remove_position_item(portfolio: Portfolio, identifier: str) -> None:
    pos = portfolio.get_position(identifier)
    if pos:
        portfolio.remove_position(pos.symbol, pos.quantity)


_REMOVE_HANDLERS = {
    RowKind.CASH: _remove_cash_item,
    RowKind.WATCHLIST: _remove_watch_item,
    RowKind.POSITION: _remove_position_item,
}
