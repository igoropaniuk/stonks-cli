# JSON output

`show`, `detail` and `feed` print JSON with `--json`, for scripts and
tools such as `jq`. New fields may be added in later releases; existing
ones keep their names.

## show

`stonks show --json` prints the same snapshot as `stonks show`:

```bash
# Market value of every position, in its own currency
stonks show --json | jq -r '.portfolios[].rows[]
  | select(.kind == "position") | "\(.symbol) \(.market_value) \(.currency)"'
```

The document holds one entry per portfolio:

```json
{
  "portfolios": [
    {
      "name": "main",
      "base_currency": "USD",
      "rows": [
        {"kind": "position", "symbol": "AAPL", "exchange": "NASDAQ",
         "currency": "USD", "price_unit": "currency", "face_value": null,
         "quantity": 10, "avg_cost": 150.0,
         "last_price": 160.0, "session": "regular", "daily_change": 10.0,
         "daily_change_pct": 6.67, "market_value": 1600.0,
         "market_value_base": 1600.0, "unrealized_pnl": 100.0,
         "unrealized_pnl_pct": 6.67, "weight_pct": 59.26},
        {"kind": "watchlist", "symbol": "TSLA", "exchange": "NASDAQ",
         "last_price": 240.0, "session": "post", "daily_change": -10.0,
         "daily_change_pct": -4.0},
        {"kind": "cash", "currency": "EUR", "amount": 1000.0, "rate": 1.1,
         "market_value": 1100.0, "weight_pct": 40.74}
      ],
      "totals": {"cost": 2600.0, "market_value": 2700.0,
                 "daily_change": 100.0, "daily_change_pct": 3.85,
                 "unrealized_pnl": 100.0, "unrealized_pnl_pct": 6.67}
    }
  ]
}
```

- Numbers are raw, not rounded. A value the table shows as `N/A` or `--`
  is `null`.
- A position's prices and values are in its `currency`. Cash `market_value`
  and all `totals` are in the portfolio's `base_currency`; `rate` converts
  one unit of the cash currency to it.
- Every row has the dashboard's wide-view values, whatever the view:
  `market_value_base` is a position's `market_value` in the base currency,
  `unrealized_pnl_pct` its P&L in percent of its cost, and `weight_pct` a
  position's or cash balance's share of the portfolio's total value. The
  totals' `unrealized_pnl_pct` is measured against the positions' cost,
  without cash.
- `price_unit` is `currency`, or `percent_of_par` for a bond. A bond's
  `avg_cost`, `last_price` and `daily_change` are then clean prices in
  percent of its `face_value` (99.0 is 99% of par), and its `market_value`
  is quantity times face value times price / 100, plus accrued interest.
- `session` is `regular`, `pre`, `post`, `closed` or `stale`.

## detail

`stonks detail SYMBOL --json` prints what `stonks detail` shows, as raw
values:

```bash
stonks detail AAPL --json | jq '.valuation.trailingPE'
```

- `summary`, `valuation` and `financials` use the key names of yfinance's
  `Ticker.info` (`previousClose`, `marketCap`, `trailingPE`,
  `profitMargins`, ...). Dates in them, such as `earningsTimestampStart`
  and `earningsTimestamp`, are Unix timestamps; ratios such as
  `profitMargins` are fractions (0.255 is 25.5%).
- `performance` maps each period to the trailing return in percent of the
  symbol (`stock`) and of the S&P 500 (`sp500`).
- `earnings` lists EPS per quarter, `revenue` revenue and net income per
  quarter in billions, and `analyst` the rating, price targets and
  recommendation counts.
- Price histories behind the detail screen's charts are not included.

## feed

`stonks feed SYMBOL --json` prints the headlines as
`{"symbol": ..., "items": [{"headline", "source", "url", "published"}]}`,
where `published` is an ISO 8601 time in UTC, or `null` when Yahoo gave
none.
