# Dashboard

Run `stonks` (or `stonks dashboard`) to open the dashboard. Prices refresh
every 60 seconds; `stonks dashboard --refresh 30` changes that.

`stonks dashboard --read-only` opens it for viewing only: `a`, `e` and `r`
are left out and the portfolio files are never written. Everything else
(details, charts, backtest, news, logs) works as usual.

- [Columns](#columns)
- [Session labels](#session-labels)
- [Keyboard shortcuts](#keyboard-shortcuts)
- [News feed](#news-feed)
- [Candlestick chart](#candlestick-chart)
- [Portfolio history](#portfolio-history)
- [Stock detail screen](#stock-detail-screen)

## Columns

| Column         | Description                                                         |
| -------------- | ------------------------------------------------------------------- |
| Instrument     | Ticker symbol                                                       |
| Exchange       | Exchange name derived from ticker suffix (e.g. NYSE/NASDAQ, Crypto) |
| Qty            | Number of shares held                                               |
| Avg Cost       | Average purchase price per share                                    |
| Last Price     | Most recent price; tagged PRE, AH, or CLS for non-regular sessions  |
| Daily Chg      | Absolute price change vs. the previous close (green / red)          |
| Daily Chg %    | Percentage change vs. the previous close (green / red)              |
| Mkt Value      | Current market value (Qty * Last Price)                             |
| Unrealized P&L | Profit/loss vs. average cost (bold green / bold red)                |

Press `c` to switch to the wide view, which adds three columns. They are
left out by default because twelve columns do not fit a 120-column
terminal; `stonks show --wide` prints them too. Columns are never cut
short: when they do not fit, scroll the table sideways. The columns of
stacked portfolios share their widths, so they stay aligned.

| Column     | Description                                                        |
| ---------- | ------------------------------------------------------------------ |
| Base Value | Mkt Value converted to the portfolio's base currency               |
| P&L %      | Unrealized P&L as a percentage of the position's cost              |
| Weight     | Base Value as a percentage of the portfolio's total, cash included |

Weights show `N/A` while any price or forex rate the total needs is missing.
Sorting by a column is kept when you switch views, unless the view drops
that column.

Both daily change columns show `--` for closed-session tickers (CLS).

A bold **TOTAL** row stays pinned to the bottom of the table, whatever the
sort order. It converts all positions and cash to the portfolio's base
currency (shown in its Exchange column) using live forex rates:

| Column         | TOTAL row shows                                                   |
| -------------- | ----------------------------------------------------------------- |
| Daily Chg      | Today's value change of all positions (`--` when markets closed)  |
| Daily Chg %    | Daily Chg as a percentage of yesterday's value (incl. cash)       |
| Mkt Value      | Market value of all positions plus cash balances                  |
| Base Value     | The same total in the wide view, where Mkt Value shows `--`       |
| Unrealized P&L | Sum of unrealized P&L across positions                            |
| P&L %          | Unrealized P&L as a percentage of the positions' cost (wide view) |

Qty, Avg Cost and Last Price show `--` in the TOTAL row. A total also shows `--`
while a price or forex rate it needs is missing.

Watchlist rows are dimmed and only show Instrument, Exchange, Last Price, and
Daily Chg columns -- all other columns display `--`.

Column widths are distributed proportionally and reflow automatically when
the terminal is resized.

## Session labels

US equities on exchanges that support extended hours show a session tag next
to the price:

| Tag      | Session                                                              |
| -------- | -------------------------------------------------------------------- |
| `PRE`    | Pre-market                                                           |
| `AH`     | After-hours / post-market                                            |
| `CLS`    | Market closed                                                        |
| `STALE`  | Exchange is open but the data source only has an earlier day's price |
| *(none)* | Regular trading hours                                                |

Non-US equities and crypto show no tag during regular hours and `CLS` when the
market is closed (using holiday-aware calendar data). A `STALE` row shows `--`
for the daily change rather than a misleading `0.00`.

## Keyboard shortcuts

| Key     | Action                                              |
| ------- | --------------------------------------------------- |
| `a`     | Add a position, cash balance or watchlist item      |
| `e`     | Edit the selected position, cash or watchlist row   |
| `r`     | Remove the selected position, cash or watchlist row |
| `Enter` | Open the detail screen for the selected row         |
| `f`     | Open the detail screen for the selected row         |
| `g`     | Open the candlestick chart (not for bonds); on the  |
|         | TOTAL row, open the portfolio history chart         |
| `Tab`   | Switch focus between portfolio tables               |
| `b`     | Run a portfolio backtest                            |
| `n`     | Toggle the news feed panel                          |
| `c`     | Switch between the default and the wide columns     |
| `l`     | Open the log viewer                                 |
| `q`     | Quit                                                |

Column headers are clickable -- click once to sort ascending, again to sort
descending.

## News feed

Press **`n`** from the dashboard to toggle the news feed panel. It shows the
most recent headlines across all your portfolio symbols and watchlist items,
sourced from Yahoo Finance. Articles older than 3 days are filtered out
automatically.

Each row shows the publication time, symbol, headline, and source. Click a
headline to open it in your browser.

## Candlestick chart

Press **`g`** on any equity or watchlist row to open an interactive OHLC
candlestick chart directly in the terminal. Press **Escape** or **Q** to
return to the dashboard.

### Time ranges

| Label    | Period   | Interval   |
| -------- | -------- | ---------- |
| `1D 1m`  | 1 day    | 1 minute   |
| `1D 2m`  | 1 day    | 2 minutes  |
| `5D 5m`  | 5 days   | 5 minutes  |
| `1M 15m` | 1 month  | 15 minutes |
| `3M 1h`  | 3 months | 1 hour     |
| `6M 1d`  | 6 months | 1 day      |
| `1Y 1d`  | 1 year   | 1 day      |
| `5Y 1wk` | 5 years  | 1 week     |

The default view opens at **5D 5m**.

### Keyboard shortcuts

| Key            | Action                             |
| -------------- | ---------------------------------- |
| `Left`         | Move cursor to the previous candle |
| `Right`        | Move cursor to the next candle     |
| `Home`         | Jump to the first (oldest) candle  |
| `End`          | Jump to the last (newest) candle   |
| `+` / `=`      | Zoom in (narrower interval)        |
| `-` / `_`      | Zoom out (wider interval)          |
| `Up`           | Expand Y-axis range                |
| `Down`         | Narrow Y-axis range                |
| `Escape` / `Q` | Close and return to the dashboard  |

When you reach the leftmost or rightmost candle, the chart automatically
prefetches older or newer data so you can scroll continuously through history.
Zooming recentres on the candle under the cursor.

## Portfolio history

Select the **TOTAL** row and press **`g`** to chart how the portfolio's
value moved over time. The portfolio file records what you hold now, not
when you bought it, so the chart shows what **today's holdings** were
worth on each past day: current quantities times that day's closing price,
converted to the base currency at that day's forex rate, plus cash.

A flat **Cost** line marks the cost basis of the charted holdings plus cash,
so the gap between the two lines is the unrealized P&L. Below the chart a
summary lists the value at the start and end of the range, the change, the
highest and lowest value and the maximum drawdown.

| Key            | Action                                           |
| -------------- | ------------------------------------------------ |
| `+` / `-`      | Shorter / longer range (1M, 3M, 6M, 1Y, 2Y, 5Y)  |
| `Up` / `Down`  | Scroll                                           |
| `Escape` / `Q` | Close and return to the dashboard                |

The default range is 1Y. Bonds, and positions or cash whose price or forex
history Yahoo doesn't have, are left out and listed above the chart.

## Stock detail screen

Press **Enter** on any equity or watchlist row to open a full-screen detail
view. Press **Escape** or **Q** to return to the dashboard.

On a bond row, **Enter** or **f** opens a bond view instead. It shows the
terms, the price source, the yield to maturity, and the clean value, accrued
interest and market value. See [Bonds](bonds.md).

The detail screen displays:

- **Performance** -- trailing returns (YTD, 1Y, 3Y, 5Y) compared side-by-side
  with the S&P 500
- **Price charts** -- interactive terminal charts for 1 Day, 1 Month, 1 Year,
  and 5 Years
- **Financial summary** -- previous close, open, bid/ask, day range, 52-week
  range, volume, market cap, P/E, EPS, earnings date, dividend yield
- **Earnings trends** -- quarterly EPS actual vs. estimate bar chart; revenue
  vs. net income chart
- **Analyst insights** -- price targets (low / mean / high), consensus rating,
  and a monthly recommendations breakdown (Strong Buy to Strong Sell)
- **Statistics** -- valuation measures and financial highlights
