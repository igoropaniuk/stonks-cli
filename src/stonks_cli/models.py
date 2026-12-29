"""Domain models for the stonks portfolio tracker."""

import math
from collections.abc import Mapping
from dataclasses import dataclass, field, fields, replace
from datetime import date
from typing import TYPE_CHECKING, Any

from stonks_cli import asset_types
from stonks_cli.bonds import BondInfo, accrued_interest, clean_value
from stonks_cli.formatting import fmt_qty

if TYPE_CHECKING:
    from stonks_cli.quote import Quote

BOND_ASSET_TYPE = asset_types.BOND


def _key(value: str) -> str:
    """Return *value* as symbols and currencies are stored and looked up."""
    return value.strip().upper()


def _code(value: str | None, what: str) -> str:
    """Return *value* as :func:`_key` does; raise if it is blank."""
    if not value or not value.strip():
        raise ValueError(f"{what} cannot be empty")
    return _key(value)


def _positive(value: float, what: str) -> None:
    if value <= 0:
        raise ValueError(f"{what} must be positive")


def to_base(
    amount: float | None, currency: str, rates: Mapping[str, float]
) -> float | None:
    """Return *amount* of *currency* in the base currency of *rates*.

    *rates* maps a currency to its rate into the base (the base itself
    maps to 1.0).  Returns None when *amount* is None or the currency has
    no rate.
    """
    rate = rates.get(currency)
    return amount * rate if amount is not None and rate is not None else None


def _assign(target: Any, **changes: Any) -> None:
    """Validate *changes* by building a new instance, then copy it over.

    Runs the same ``__post_init__`` checks as construction, and leaves
    *target* untouched when they fail.
    """
    new = replace(target, **changes)
    for f in fields(target):
        setattr(target, f.name, getattr(new, f.name))


@dataclass
class CashPosition:
    """A cash holding in a given currency.

    Attributes:
        currency: ISO 4217 currency code (e.g. 'USD', 'EUR').
        amount: Amount of cash held (positive).
    """

    currency: str
    amount: float

    def __post_init__(self) -> None:
        self.currency = _code(self.currency, "Currency")
        _positive(self.amount, "Amount")

    def update(self, currency: str, amount: float) -> None:
        """Update all fields with the same checks as construction."""
        _assign(self, currency=currency, amount=amount)

    def base_value(self, rates: Mapping[str, float]) -> float | None:
        """Return the amount in the base currency of *rates*, or None."""
        return to_base(self.amount, self.currency, rates)


@dataclass
class Position:
    """Represents a single holding in the portfolio.

    Attributes:
        symbol: The stock ticker (e.g. 'AAPL'), or any unique label for a bond.
        quantity: Number of shares held, or number of bonds for a bond.
        avg_cost: Average cost per share paid.  For a bond this is the clean
            purchase price in percent of par (e.g. ``100.47``).
        currency: Currency of the position (default 'USD').
        bond: Bond terms.  When set, the position is valued as a bond and
            ``asset_type`` is forced to ``"bond"``.
    """

    symbol: str
    quantity: int | float
    avg_cost: float
    currency: str = "USD"
    asset_type: str | None = None
    external_id: str | None = None
    bond: BondInfo | None = None

    def __post_init__(self) -> None:
        self.symbol = _code(self.symbol, "Symbol")
        _positive(self.quantity, "Quantity")
        _positive(self.avg_cost, "Average cost")
        self.currency = _code(self.currency, "Currency")
        self.asset_type = asset_types.normalize(self.asset_type)
        if self.bond is not None:
            self.asset_type = BOND_ASSET_TYPE

    def update(
        self,
        symbol: str,
        quantity: int | float,
        avg_cost: float,
        currency: str,
        asset_type: str | None = None,
        external_id: str | None = None,
        bond: BondInfo | None = None,
    ) -> None:
        """Update all fields with the same checks as construction."""
        _assign(
            self,
            symbol=symbol,
            quantity=quantity,
            avg_cost=avg_cost,
            currency=currency,
            asset_type=asset_type,
            external_id=external_id,
            bond=bond,
        )

    @property
    def is_bond(self) -> bool:
        """True when the position carries bond terms."""
        return self.bond is not None

    def market_value(self, last_price: float, as_of: date | None = None) -> float:
        """Return total market value at the given price.

        For a bond, *last_price* is a clean price in percent of par and the
        result includes interest accrued up to *as_of* (default: today),
        i.e. what the position would fetch if sold.
        """
        if self.bond is None:
            return self.quantity * last_price
        settle = as_of or date.today()
        return clean_value(
            self.bond, self.quantity, last_price
        ) + self.quantity * accrued_interest(self.bond, settle)

    def base_value(
        self, last_price: float | None, rates: Mapping[str, float]
    ) -> float | None:
        """Return the market value in the base currency of *rates*, or None."""
        if last_price is None:
            return None
        return to_base(self.market_value(last_price), self.currency, rates)

    def unrealized_pnl(self, last_price: float) -> float:
        """Return unrealized P&L at the given price.

        For a bond the P&L is measured on the clean price, so accrued
        interest (income, not a price gain) is excluded.
        """
        if self.bond is None:
            return (last_price - self.avg_cost) * self.quantity
        return clean_value(self.bond, self.quantity, last_price - self.avg_cost)

    def cost_basis(self) -> float:
        """Return what the position cost: quantity times average cost.

        For a bond the cost is measured on the clean price, matching
        :meth:`unrealized_pnl`.
        """
        if self.bond is None:
            return self.avg_cost * self.quantity
        return clean_value(self.bond, self.quantity, self.avg_cost)

    def value_change(self, price_change: float) -> float:
        """Return how much the position's value moves for a *price_change*."""
        if self.bond is None:
            return price_change * self.quantity
        return clean_value(self.bond, self.quantity, price_change)


@dataclass
class WatchlistItem:
    """A ticker tracked for price only (no holdings).

    Attributes:
        symbol: The stock ticker (e.g. 'TSLA').
    """

    symbol: str
    asset_type: str | None = None
    external_id: str | None = None

    def __post_init__(self) -> None:
        self.symbol = _code(self.symbol, "Symbol")
        self.asset_type = asset_types.normalize(self.asset_type)

    def update(
        self,
        symbol: str,
        asset_type: str | None = None,
        external_id: str | None = None,
    ) -> None:
        """Update all fields with the same checks as construction."""
        _assign(self, symbol=symbol, asset_type=asset_type, external_id=external_id)


@dataclass
class Portfolio:
    """A collection of positions and cash holdings.

    Attributes:
        positions: List of current stock holdings.
        cash: List of cash holdings by currency.
        base_currency: Currency used for the portfolio total (default 'USD').
        name: Human-readable label for the portfolio (optional).
    """

    positions: list[Position] = field(default_factory=list)
    cash: list[CashPosition] = field(default_factory=list)
    watchlist: list[WatchlistItem] = field(default_factory=list)
    base_currency: str = "USD"
    name: str | None = None

    def __post_init__(self) -> None:
        self.base_currency = _code(self.base_currency, "Base currency")
        symbols = [p.symbol for p in self.positions]
        if len(symbols) != len(set(symbols)):
            raise ValueError("Duplicate symbols in portfolio")
        watch_symbols = [w.symbol for w in self.watchlist]
        if len(watch_symbols) != len(set(watch_symbols)):
            raise ValueError("Duplicate symbols in watchlist")
        currencies = [c.currency for c in self.cash]
        if len(currencies) != len(set(currencies)):
            raise ValueError("Duplicate currencies in cash positions")

    def label(self, index: int) -> str:
        """Return the portfolio's name, or "Portfolio N" for the *index*-th."""
        return self.name or f"Portfolio {index + 1}"

    def get_cash(self, currency: str) -> CashPosition | None:
        """Return the cash position for *currency*, or None if not held."""
        currency = _key(currency)
        return next((c for c in self.cash if c.currency == currency), None)

    def add_cash(self, currency: str, amount: float) -> None:
        """Add *amount* of *currency* cash.

        If a cash position for the currency already exists, the amount is
        increased.  Otherwise a new cash position is created.
        """
        existing = self.get_cash(currency)
        if existing is not None:
            existing.amount += amount
        else:
            self.cash.append(CashPosition(currency=currency, amount=amount))

    def remove_cash(self, currency: str, amount: float) -> None:
        """Remove *amount* of *currency* cash.

        If *amount* equals the full holding the position is deleted.

        Raises:
            ValueError: If the currency is not held or amount exceeds the holding.
        """
        existing = self.get_cash(currency)
        if existing is None:
            raise ValueError(f"No {_key(currency)} cash position in portfolio")
        if amount > existing.amount:
            raise ValueError(
                f"Cannot remove {amount:.2f} {existing.currency}: "
                f"only {existing.amount:.2f} held"
            )
        if amount == existing.amount:
            self.cash.remove(existing)
        else:
            existing.amount -= amount

    def get_position(self, symbol: str) -> Position | None:
        """Return the position for *symbol*, or None if not held."""
        symbol = _key(symbol)
        return next((p for p in self.positions if p.symbol == symbol), None)

    def add_position(
        self,
        symbol: str,
        quantity: int | float,
        avg_cost: float,
        *,
        currency: str | None = None,
        asset_type: str | None = None,
        external_id: str | None = None,
        bond: BondInfo | None = None,
    ) -> Position:
        """Add *quantity* bought at *avg_cost* and return the position.

        A symbol already held is topped up: its quantity grows and its
        average cost becomes the weighted average.  Its currency stays,
        and an asset type, ID or bond terms replace the stored ones only
        when given, so a top-up never clears them.  Otherwise a new
        position is created from all the arguments.

        Raises:
            ValueError: If any value fails the :class:`Position` checks.
        """
        # Builds (and so validates) the new lot even for a top-up.
        lot = Position(
            symbol=symbol,
            quantity=quantity,
            avg_cost=avg_cost,
            currency=currency or "USD",
            asset_type=asset_type,
            external_id=external_id,
            bond=bond,
        )
        existing = self.get_position(lot.symbol)
        if existing is None:
            self.positions.append(lot)
            return lot
        total_qty = existing.quantity + lot.quantity
        _assign(
            existing,
            quantity=total_qty,
            avg_cost=(
                existing.quantity * existing.avg_cost + lot.quantity * lot.avg_cost
            )
            / total_qty,
            asset_type=lot.asset_type if asset_type else existing.asset_type,
            external_id=external_id or existing.external_id,
            bond=bond or existing.bond,
        )
        return existing

    def all_items(self) -> list["Position | WatchlistItem"]:
        """Return all positions and watchlist items as a flat list."""
        return list(self.positions) + list(self.watchlist)

    def get_watch(self, symbol: str) -> WatchlistItem | None:
        """Return the watchlist item for *symbol*, or None if not watched."""
        symbol = _key(symbol)
        return next((w for w in self.watchlist if w.symbol == symbol), None)

    def add_watch(
        self,
        symbol: str,
        asset_type: str | None = None,
        external_id: str | None = None,
    ) -> WatchlistItem:
        """Add *symbol* to the watchlist and return the new item.

        Raises:
            ValueError: If the symbol is empty or already on the watchlist.
        """
        if self.get_watch(symbol) is not None:
            raise ValueError(f"'{_key(symbol)}' is already in the watchlist")
        item = WatchlistItem(
            symbol=symbol, asset_type=asset_type, external_id=external_id
        )
        self.watchlist.append(item)
        return item

    def remove_watch(self, symbol: str) -> None:
        """Remove *symbol* from the watchlist.

        Raises:
            ValueError: If the symbol is not on the watchlist.
        """
        existing = self.get_watch(symbol)
        if existing is None:
            raise ValueError(f"'{_key(symbol)}' is not in the watchlist")
        self.watchlist.remove(existing)

    def set_base_currency(self, currency: str) -> None:
        """Set the base currency used for the portfolio total.

        Raises:
            ValueError: If *currency* is not a three-letter alphabetic code.
        """
        code = currency.strip().upper()
        if len(code) != 3 or not code.isalpha():
            raise ValueError(
                f"Invalid currency code '{currency}': expected a three-letter "
                "ISO 4217 code such as USD or EUR"
            )
        self.base_currency = code

    def set_name(self, name: str | None) -> None:
        """Set the portfolio display name; ``None`` or blank clears it."""
        cleaned = (name or "").strip()
        self.name = cleaned or None

    def remove_position(self, symbol: str, quantity: int | float) -> None:
        """Remove shares from the portfolio.

        If *quantity* equals the full holding the position is deleted.
        If *quantity* is less, the holding is reduced.

        Raises:
            ValueError: If the symbol is not held or quantity exceeds the holding.
        """
        existing = self.get_position(symbol)
        if existing is None:
            raise ValueError(f"Position '{_key(symbol)}' not found in portfolio")
        if quantity > existing.quantity:
            raise ValueError(
                f"Cannot remove {fmt_qty(quantity)} shares of {existing.symbol}: "
                f"only {fmt_qty(existing.quantity)} held"
            )
        if quantity == existing.quantity:
            self.positions.remove(existing)
        else:
            existing.quantity -= quantity


@dataclass
class PortfolioTotals:
    """Portfolio-wide sums in base currency; None when data is incomplete.

    Attributes:
        cost: Cost basis of all positions plus cash balances.
        daily_chg: Today's value change of all positions; None also when no
            position has a daily change (e.g. every market is closed).
        mkt_value: Market value of all positions plus cash balances.
        pnl: Unrealized P&L of all positions.
        position_cost: Cost basis of all positions, without cash.
    """

    cost: float | None
    daily_chg: float | None
    mkt_value: float | None
    pnl: float | None
    position_cost: float | None = None

    @property
    def chg_pct(self) -> float | None:
        """Return today's change as a percentage of yesterday's portfolio value.

        Yesterday's value is ``mkt_value - daily_chg``, so cash and positions in
        closed markets count toward it.  None when either total is unknown or
        yesterday's value is zero.
        """
        if self.daily_chg is None or self.mkt_value is None:
            return None
        prev_value = self.mkt_value - self.daily_chg
        if prev_value == 0:
            return None
        return self.daily_chg / prev_value * 100

    @property
    def pnl_pct(self) -> float | None:
        """Return the unrealized P&L as a percentage of the positions' cost.

        Cash is left out of the cost, since it has no P&L.  None when either
        total is unknown or no position has a cost.
        """
        if self.pnl is None or not self.position_cost:
            return None
        return self.pnl / self.position_cost * 100


def _finite_or_none(value: float | None) -> float | None:
    # An infinite or NaN total (a bad manual bond price) is unknown, not a
    # value: it would show as inf and make every weight 0 or NaN.
    return value if value is not None and math.isfinite(value) else None


def portfolio_totals(
    portfolio: "Portfolio",
    quotes: "Mapping[str, Quote]",
    rates: dict[str, float],
) -> PortfolioTotals:
    """Return the :class:`PortfolioTotals` of *portfolio* in base currency.

    Cash counts toward cost and market value at face value, so
    ``mkt_value - cost == pnl`` for a portfolio of plain equities.

    Args:
        portfolio: The portfolio to sum up.
        quotes: Market quotes keyed by symbol.
        rates: Forex conversion rates to base currency, keyed by currency.
    """
    cost: float | None = 0.0
    position_cost: float | None = 0.0
    pnl: float | None = 0.0
    daily_chg: float | None = 0.0
    any_chg = False

    def add(acc: float | None, amount: float | None) -> float | None:
        return acc + amount if acc is not None and amount is not None else None

    for pos in portfolio.positions:
        if pos.currency not in rates:
            cost = position_cost = pnl = daily_chg = None
            break
        basis = to_base(pos.cost_basis(), pos.currency, rates)
        cost, position_cost = add(cost, basis), add(position_cost, basis)
        quote = quotes.get(pos.symbol)
        price = quote.price if quote else None
        if quote is None or price is None:
            pnl = daily_chg = None
            continue
        pnl = add(pnl, to_base(pos.unrealized_pnl(price), pos.currency, rates))
        chg = quote.change_abs()
        if chg is not None and daily_chg is not None:
            daily_chg = add(
                daily_chg, to_base(pos.value_change(chg), pos.currency, rates)
            )
            any_chg = True
    for cash_pos in portfolio.cash:
        if cash_pos.currency not in rates:
            cost = None
            break
        cost = add(cost, cash_pos.base_value(rates))
    return PortfolioTotals(
        cost=cost,
        daily_chg=daily_chg if any_chg else None,
        mkt_value=_finite_or_none(portfolio_total(portfolio, quotes, rates)),
        pnl=pnl,
        position_cost=position_cost,
    )


def portfolio_total(
    portfolio: "Portfolio",
    quotes: "Mapping[str, Quote]",
    rates: dict[str, float],
) -> float | None:
    """Return the total portfolio value in base currency, or None if data is incomplete.

    Args:
        portfolio: The portfolio to value.
        quotes: Market quotes keyed by symbol.
        rates: Forex conversion rates to base currency, keyed by position currency.
    """
    total = 0.0
    for pos in portfolio.positions:
        quote = quotes.get(pos.symbol)
        value = pos.base_value(quote.price if quote else None, rates)
        if value is None:
            return None
        total += value
    for cash_pos in portfolio.cash:
        cash = cash_pos.base_value(rates)
        if cash is None:
            return None
        total += cash
    return total


def combined_portfolio_total(
    portfolios: "list[Portfolio]",
    quotes: "Mapping[str, Quote]",
    forex_rates: dict[str, dict[str, float]],
) -> tuple[float | None, str]:
    """Return ``(total, base_currency)`` summed across all *portfolios*.

    The aggregate is computed in the *first* portfolio's ``base_currency`` --
    every position and cash balance across every portfolio is converted into
    that currency using ``forex_rates[base]``.  ``base`` is returned alongside
    the total so callers can render the label without having to look it up
    themselves.

    Returns ``(None, base)`` when any underlying portfolio's value cannot be
    computed (missing price or forex rate) so the UI can render "N/A" rather
    than a misleading partial sum.  Returns ``(None, "USD")`` when the list
    is empty.

    Args:
        portfolios: Loaded portfolios to aggregate.
        quotes: Market quotes keyed by symbol (shared across all portfolios).
        forex_rates: Nested forex map ``{base_currency: {position_currency: rate}}``.
    """
    if not portfolios:
        return None, "USD"
    base = portfolios[0].base_currency
    rates = forex_rates.get(base, {})
    total = 0.0
    for p in portfolios:
        sub = portfolio_total(p, quotes, rates)
        if sub is None:
            return None, base
        total += sub
    return total, base
