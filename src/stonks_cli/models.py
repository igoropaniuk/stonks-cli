"""Domain models for the stonks portfolio tracker."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from typing import TYPE_CHECKING

from stonks_cli.bonds import BondInfo, accrued_interest, clean_value
from stonks_cli.market_session import Session

if TYPE_CHECKING:
    from stonks_cli.quote import Quote

BOND_ASSET_TYPE = "bond"


def _fmt_qty(qty: int | float) -> str:
    """Format a quantity for messages: ``100`` not ``100.0``, ``0.25`` as is."""
    return str(int(qty)) if float(qty).is_integer() else str(qty)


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
        if not self.currency:
            raise ValueError("Currency cannot be empty")
        if self.amount <= 0:
            raise ValueError("Amount must be positive")
        self.currency = self.currency.upper()

    def update(self, currency: str, amount: float) -> None:
        """Update all fields with the same normalisation as __post_init__."""
        if not currency:
            raise ValueError("Currency cannot be empty")
        if amount <= 0:
            raise ValueError("Amount must be positive")
        self.currency = currency.upper()
        self.amount = amount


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
        if not self.symbol:
            raise ValueError("Symbol cannot be empty")
        if self.quantity <= 0:
            raise ValueError("Quantity must be positive")
        if self.avg_cost <= 0:
            raise ValueError("Average cost must be positive")
        if not self.currency or not self.currency.strip():
            raise ValueError("Currency cannot be empty")
        self.symbol = self.symbol.upper()
        self.currency = self.currency.strip().upper()
        if self.asset_type is not None:
            self.asset_type = self.asset_type.lower()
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
        """Update all fields with the same normalisation as __post_init__."""
        if not symbol:
            raise ValueError("Symbol cannot be empty")
        if quantity <= 0:
            raise ValueError("Quantity must be positive")
        if avg_cost <= 0:
            raise ValueError("Average cost must be positive")
        if not currency or not currency.strip():
            raise ValueError("Currency cannot be empty")
        self.symbol = symbol.upper()
        self.quantity = quantity
        self.avg_cost = avg_cost
        self.currency = currency.strip().upper()
        self.asset_type = asset_type.lower() if asset_type is not None else None
        self.external_id = external_id
        self.bond = bond
        if bond is not None:
            self.asset_type = BOND_ASSET_TYPE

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
        if not self.symbol:
            raise ValueError("Symbol cannot be empty")
        self.symbol = self.symbol.upper()
        if self.asset_type is not None:
            self.asset_type = self.asset_type.lower()

    def update(
        self,
        symbol: str,
        asset_type: str | None = None,
        external_id: str | None = None,
    ) -> None:
        """Update all fields with the same normalisation as __post_init__."""
        if not symbol:
            raise ValueError("Symbol cannot be empty")
        self.symbol = symbol.upper()
        self.asset_type = asset_type.lower() if asset_type is not None else None
        self.external_id = external_id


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
        self.base_currency = self.base_currency.upper()
        symbols = [p.symbol for p in self.positions]
        if len(symbols) != len(set(symbols)):
            raise ValueError("Duplicate symbols in portfolio")
        watch_symbols = [w.symbol for w in self.watchlist]
        if len(watch_symbols) != len(set(watch_symbols)):
            raise ValueError("Duplicate symbols in watchlist")
        currencies = [c.currency for c in self.cash]
        if len(currencies) != len(set(currencies)):
            raise ValueError("Duplicate currencies in cash positions")

    def get_cash(self, currency: str) -> CashPosition | None:
        """Return the cash position for *currency*, or None if not held."""
        currency = currency.upper()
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
            raise ValueError(f"No {currency.upper()} cash position in portfolio")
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
        symbol = symbol.upper()
        return next((p for p in self.positions if p.symbol == symbol), None)

    def add_position(self, symbol: str, quantity: int | float, avg_cost: float) -> None:
        """Add shares to the portfolio.

        If the symbol is already held, quantity is increased and avg_cost is
        recalculated as a weighted average.  Otherwise a new position is created.
        """
        existing = self.get_position(symbol)
        if existing is not None:
            total_qty = existing.quantity + quantity
            existing.avg_cost = (
                existing.quantity * existing.avg_cost + quantity * avg_cost
            ) / total_qty
            existing.quantity = total_qty
        else:
            self.positions.append(
                Position(symbol=symbol, quantity=quantity, avg_cost=avg_cost)
            )

    def all_items(self) -> list["Position | WatchlistItem"]:
        """Return all positions and watchlist items as a flat list."""
        return list(self.positions) + list(self.watchlist)

    def get_watch(self, symbol: str) -> WatchlistItem | None:
        """Return the watchlist item for *symbol*, or None if not watched."""
        symbol = symbol.upper()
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
            raise ValueError(f"'{symbol.upper()}' is already in the watchlist")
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
            raise ValueError(f"'{symbol.upper()}' is not in the watchlist")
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
            raise ValueError(f"Position '{symbol.upper()}' not found in portfolio")
        if quantity > existing.quantity:
            raise ValueError(
                f"Cannot remove {_fmt_qty(quantity)} shares of {existing.symbol}: "
                f"only {_fmt_qty(existing.quantity)} held"
            )
        if quantity == existing.quantity:
            self.positions.remove(existing)
        else:
            existing.quantity -= quantity


def collect_all_items(
    portfolios: "list[Portfolio]",
) -> "list[Position | WatchlistItem]":
    """Return a deduplicated flat list of positions and watchlist items.

    When the same symbol appears in multiple portfolios, the first occurrence
    is kept and subsequent ones are skipped.  Intended for use-cases that need
    to probe all symbols without per-portfolio context (e.g. doctor checks).
    """
    seen: set[str] = set()
    result: list[Position | WatchlistItem] = []
    for portfolio in portfolios:
        for item in portfolio.all_items():
            if item.symbol not in seen:
                seen.add(item.symbol)
                result.append(item)
    return result


def daily_change_pct(last: float, prev: float | None, session: str) -> float | None:
    """Return the daily change as a percentage, or None when it cannot be computed.

    Returns None when *prev* is absent/zero or the market session is 'closed'.
    """
    if prev is None or prev == 0 or session in (Session.CLOSED, Session.STALE):
        return None
    return (last - prev) / prev * 100


def daily_change_abs(
    last: float | None, prev: float | None, session: str
) -> float | None:
    """Return the daily change in price units, or None when it cannot be computed.

    Returns None when either price is absent or the market session is
    'closed' or 'stale'.
    """
    if last is None or prev is None or session in (Session.CLOSED, Session.STALE):
        return None
    return last - prev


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
    for pos in portfolio.positions:
        rate = rates.get(pos.currency)
        quote = quotes.get(pos.symbol)
        price = quote.price if quote else None
        if rate is None:
            cost = position_cost = pnl = daily_chg = None
            break
        if cost is not None:
            cost += pos.cost_basis() * rate
        if position_cost is not None:
            position_cost += pos.cost_basis() * rate
        if quote is None or price is None:
            pnl = daily_chg = None
            continue
        if pnl is not None:
            pnl += pos.unrealized_pnl(price) * rate
        chg = quote.change_abs()
        if chg is not None and daily_chg is not None:
            daily_chg += pos.value_change(chg) * rate
            any_chg = True
    for cash_pos in portfolio.cash:
        rate = rates.get(cash_pos.currency)
        if rate is None:
            cost = None
            break
        if cost is not None:
            cost += cash_pos.amount * rate
    return PortfolioTotals(
        cost=cost,
        daily_chg=daily_chg if any_chg else None,
        mkt_value=portfolio_total(portfolio, quotes, rates),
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
        price = quote.price if quote else None
        rate = rates.get(pos.currency)
        if price is None or rate is None:
            return None
        total += pos.market_value(price) * rate
    for cash_pos in portfolio.cash:
        rate = rates.get(cash_pos.currency)
        if rate is None:
            return None
        total += cash_pos.amount * rate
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
