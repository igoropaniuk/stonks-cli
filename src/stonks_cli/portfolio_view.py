"""Portfolio rows and totals, as every view shows them.

:func:`portfolio_view` computes one :class:`RowData` per holding and the
portfolio's :class:`PortfolioTotals` from one market snapshot;
:func:`row_cells` and :func:`total_cells` turn them into text.  The
dashboard only adds colors and sort keys on top, ``stonks show`` prints
the text as it is, and the JSON output uses the numbers, so every view
gives the same value for the same row.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from enum import Enum, auto
from typing import TypeVar

from stonks_cli.exchanges import exchange_label
from stonks_cli.formatting import fmt_chg, fmt_price, fmt_qty
from stonks_cli.market import MarketSnapshot
from stonks_cli.market_session import Session
from stonks_cli.models import Portfolio, PortfolioTotals, portfolio_totals
from stonks_cli.quote import Quote

T = TypeVar("T")

TABLE_COLUMNS = (
    "Instrument",
    "Exchange",
    "Qty",
    "Avg Cost",
    "Last Price",
    "Daily Chg",
    "Daily Chg %",
    "Mkt Value",
    "Base Value",
    "Unrealized P&L",
    "P&L %",
    "Weight",
)

# Columns only the wide view shows (``c`` in the TUI, ``stonks show --wide``):
# all twelve do not fit a 120-column terminal.
WIDE_ONLY_COLUMNS = ("Base Value", "P&L %", "Weight")


def visible_columns(wide: bool) -> tuple[int, ...]:
    """Return the indexes into TABLE_COLUMNS of the columns a view shows."""
    return tuple(
        i
        for i, label in enumerate(TABLE_COLUMNS)
        if wide or label not in WIDE_ONLY_COLUMNS
    )


def pick_columns(cells: Sequence[T], columns: tuple[int, ...]) -> tuple[T, ...]:
    """Return the cells of *columns*, as :func:`visible_columns` gives them."""
    return tuple(cells[i] for i in columns)


class RowKind(Enum):
    POSITION = auto()
    WATCHLIST = auto()
    CASH = auto()


@dataclass
class RowData:
    """All computed values for one table row, presentation-agnostic."""

    kind: RowKind
    symbol: str  # ticker for positions/watchlist, currency code for cash
    exchange: str  # exchange label (or "Cash")
    qty: float | None  # shares / cash amount; None for watchlist
    avg_cost: float | None  # per-share cost; None for watchlist/cash
    last: float | None  # last price or FX rate for cash; None when unavailable
    session: str  # Session.* value
    chg_pct: float | None  # daily change %; None when not computable
    chg_abs: float | None  # daily change in price units; None when not computable
    mkt_value: (
        float | None
    )  # qty * last (base currency for cash); None when unavailable
    pnl: float | None  # unrealised P&L; None for watchlist/cash
    # Currency of avg_cost, last, mkt_value and pnl; for cash, the balance's
    # currency (mkt_value is then in base currency).  None for watchlist.
    currency: str | None = None
    # mkt_value converted to the portfolio's base currency.
    base_value: float | None = None
    # pnl as a percentage of the position's cost basis.
    pnl_pct: float | None = None
    # base_value as a percentage of the portfolio's total value.
    weight: float | None = None
    # Par amount of one bond for a bond position, whose avg_cost, last and
    # chg_abs are then in percent of par.  None for anything else.
    face_value: float | None = None


# Exchange-column label for a bond that no source could price.
UNPRICED_BOND_LABEL = "Bond"


def _exchange_cell(
    symbol: str, quote: Quote, asset_type: str | None, is_bond: bool = False
) -> str:
    """Return the Exchange cell: a bond's price source, else its exchange.

    *is_bond* marks a bond position, labelled "Bond" while no source has
    priced it.  A watchlist item tagged ``asset_type: bond`` shares the
    position's quote, so it shows the same source.
    """
    if quote.source_label is not None:
        return quote.source_label
    if is_bond:
        return UNPRICED_BOND_LABEL
    return exchange_label(symbol, quote.exchange, asset_type)


@dataclass
class PortfolioView:
    """One portfolio's rows and totals from one market snapshot."""

    rows: list[RowData]
    totals: PortfolioTotals
    base_currency: str


def portfolio_view(portfolio: Portfolio, snap: MarketSnapshot) -> PortfolioView:
    """Return the rows and totals of *portfolio*, computed once from *snap*."""
    totals = portfolio_totals(
        portfolio, snap.quotes, snap.rates(portfolio.base_currency)
    )
    return PortfolioView(
        rows=build_row_data(portfolio, snap, totals),
        totals=totals,
        base_currency=portfolio.base_currency,
    )


def build_row_data(
    portfolio: Portfolio, snap: MarketSnapshot, totals: PortfolioTotals
) -> list[RowData]:
    """Return one :class:`RowData` per portfolio item (positions, watchlist, cash).

    Args:
        portfolio: The portfolio to compute rows for.
        snap: Market data; forex rates are taken for the portfolio's base
            currency.
        totals: The portfolio's totals; weights are shares of its value.
    """
    rows: list[RowData] = []
    rates = snap.rates(portfolio.base_currency)
    total = totals.mkt_value

    def weight(base_value: float | None) -> float | None:
        if base_value is None or not total:
            return None
        return base_value / total * 100

    for pos in portfolio.positions:
        quote = snap.quote(pos.symbol)
        last = quote.price
        mkt_value = pos.market_value(last) if last is not None else None
        pnl = pos.unrealized_pnl(last) if last is not None else None
        base_value = pos.base_value(last, rates)
        cost = pos.cost_basis()
        rows.append(
            RowData(
                kind=RowKind.POSITION,
                symbol=pos.symbol,
                exchange=_exchange_cell(pos.symbol, quote, pos.asset_type, pos.is_bond),
                qty=pos.quantity,
                avg_cost=pos.avg_cost,
                last=last,
                session=quote.session,
                chg_pct=quote.change_pct(),
                chg_abs=quote.change_abs(),
                mkt_value=mkt_value,
                pnl=pnl,
                currency=pos.currency,
                base_value=base_value,
                pnl_pct=pnl / cost * 100 if pnl is not None and cost else None,
                weight=weight(base_value),
                face_value=pos.bond.face_value if pos.bond is not None else None,
            )
        )

    for item in portfolio.watchlist:
        quote = snap.quote(item.symbol)
        rows.append(
            RowData(
                kind=RowKind.WATCHLIST,
                symbol=item.symbol,
                exchange=_exchange_cell(item.symbol, quote, item.asset_type),
                qty=None,
                avg_cost=None,
                last=quote.price,
                session=quote.session,
                chg_pct=quote.change_pct(),
                chg_abs=quote.change_abs(),
                mkt_value=None,
                pnl=None,
            )
        )

    for cash_pos in portfolio.cash:
        rate = rates.get(cash_pos.currency)  # shown as the cash row's "price"
        base_value = cash_pos.base_value(rates)
        rows.append(
            RowData(
                kind=RowKind.CASH,
                symbol=cash_pos.currency,
                exchange="Cash",
                qty=cash_pos.amount,
                avg_cost=1.0,
                last=rate,
                session=Session.REGULAR,
                chg_pct=None,
                chg_abs=None,
                mkt_value=base_value,
                pnl=None,
                currency=cash_pos.currency,
                base_value=base_value,
                weight=weight(base_value),
            )
        )

    return rows


def _num(value: float | None, spec: str, missing: str) -> str:
    return missing if value is None else format(value, spec)


def _fmt_weight(weight: float | None, missing: str) -> str:
    return missing if weight is None else f"{weight:.2f}%"


def row_cells(rd: RowData) -> tuple[str, ...]:
    """Return the text of each cell of *rd*, one per TABLE_COLUMNS entry.

    This is the only place a row is formatted: the TUI styles these strings
    and ``stonks show`` prints them as they are.  ``--`` marks a column that
    does not apply to the row, ``N/A`` a value that could not be fetched.
    """
    if rd.kind == RowKind.CASH:
        assert rd.qty is not None
        return (
            rd.symbol,
            rd.exchange,
            f"{rd.qty:,.2f}",
            "1.00",
            _num(rd.last, ".4f", "N/A"),
            "--",
            "--",
            _num(rd.mkt_value, ",.2f", "N/A"),
            _num(rd.base_value, ",.2f", "N/A"),
            "--",
            "--",
            _fmt_weight(rd.weight, "N/A"),
        )
    # A held position without a price has a value we could not compute; a
    # watchlist item has none at all.
    missing = "N/A" if rd.kind == RowKind.POSITION else "--"
    return (
        rd.symbol,
        rd.exchange,
        fmt_qty(rd.qty) if rd.qty is not None else "--",
        _num(rd.avg_cost, ".2f", "--"),
        fmt_price(rd.last, rd.session),
        _num(rd.chg_abs, "+.2f", "--"),
        fmt_chg(rd.chg_pct),
        _num(rd.mkt_value, ",.2f", missing),
        _num(rd.base_value, ",.2f", missing),
        _num(rd.pnl, "+,.2f", missing),
        fmt_chg(rd.pnl_pct) if rd.pnl_pct is not None else missing,
        _fmt_weight(rd.weight, missing),
    )


def _signed(value: float | None) -> str:
    return "--" if value is None else f"{value:+,.2f}"


def total_cells(
    totals: PortfolioTotals, base_currency: str, wide: bool = False
) -> tuple[str, ...]:
    """Return the text of the TOTAL row, one per TABLE_COLUMNS entry.

    Totals are in *base_currency*, shown in the Exchange column.  The total
    value sits under "Base Value" in the *wide* view: "Mkt Value" holds
    amounts in each position's own currency, which do not add up.  The
    compact view has no "Base Value", so there it sits under "Mkt Value".
    Columns with no meaningful sum (quantity, avg cost, price, weight) and
    unknown totals show ``--``.  The total cost is not shown: it would sit
    under "Avg Cost".
    """
    total = _num(totals.mkt_value, ",.2f", "--")
    return (
        "TOTAL",
        base_currency,
        "--",
        "--",
        "--",
        _signed(totals.daily_chg),
        fmt_chg(totals.chg_pct),
        "--" if wide else total,
        total,
        _signed(totals.pnl),
        fmt_chg(totals.pnl_pct),
        "--",
    )
