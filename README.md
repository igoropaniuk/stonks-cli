# stonks-cli

[![PyPI version](https://img.shields.io/pypi/v/stonks-cli.svg)](https://pypi.org/project/stonks-cli/)
[![Python versions](https://img.shields.io/pypi/pyversions/stonks-cli.svg)](https://pypi.org/project/stonks-cli/)
[![Install](https://img.shields.io/badge/install-pip%20install%20stonks--cli-blue)](https://pypi.org/project/stonks-cli/)
[![Downloads](https://img.shields.io/pypi/dm/stonks-cli)](https://pypi.org/project/stonks-cli/)
[![CI](https://github.com/igoropaniuk/stonks-cli/actions/workflows/ci.yml/badge.svg)](https://github.com/igoropaniuk/stonks-cli/actions)
[![Coverage](https://img.shields.io/codecov/c/github/igoropaniuk/stonks-cli)](https://codecov.io/gh/igoropaniuk/stonks-cli)
[![License](https://img.shields.io/github/license/igoropaniuk/stonks-cli)](https://github.com/igoropaniuk/stonks-cli/blob/main/LICENSE)
[![CLI](https://img.shields.io/badge/CLI-Click-green)](https://click.palletsprojects.com/)

Track your investment portfolio directly from the terminal.

![demo](docs/assets/demo.gif)

**Quick start:**

```bash
pip install stonks-cli
stonks demo # create demo portfolio
```

**Features:**

- **Terminal dashboard (TUI)** -- live prices with auto-refresh
- **Extended-hours quotes** -- PRE / AH / CLS session labels for US equities
- **Candlestick chart screen** -- zoomable OHLC chart
- **News feed panel** -- per-symbol headlines
- **Stock detail screen** -- charts, earnings, analyst insights, key statistics
- **Backtesting** -- simulate historical portfolio performance vs. a benchmark
- **Watchlist** -- track symbols without a position; dimmed in the dashboard
- **Cryptocurrency** -- `BTC-USD`-style symbols priced via CoinGecko
- **Bonds** -- Treasuries priced from Treasury data, others at a manual price
- **Multi-portfolio** -- side-by-side YAML files with multiple `-p` flags
- **Multi-currency** -- totals converted to a base currency using forex rates

## Table of Contents

- [Installation](#installation)
- [Portfolio configuration](#portfolio-configuration)
- [Usage](#usage)
- [Dashboard](#dashboard)
  - [Columns](#columns)
  - [Session labels](#session-labels)
  - [Keyboard shortcuts](#keyboard-shortcuts)
- [News feed](#news-feed)
- [Candlestick chart](#candlestick-chart)
- [Portfolio history](#portfolio-history)
  - [Time ranges](#time-ranges)
  - [Keyboard shortcuts](#keyboard-shortcuts-1)
- [Stock detail screen](#stock-detail-screen)
- [Logging](#logging)
- [Running with Docker](#running-with-docker)
  - [Build the image](#build-the-image)
  - [Run the container](#run-the-container)
- [Backtesting](#backtesting)
- [Market analysis](#market-analysis)
- [Contributing](#contributing)
- [License](#license)

---

## Installation

**Requirements:** Python 3.11+

### [Homebrew](https://brew.sh/) (macOS / Linux)

```bash
brew tap igoropaniuk/tap
brew install stonks-cli
```

### [pip](https://pip.pypa.io/)

```bash
pip install stonks-cli
```

### [pipx](https://pipx.pypa.io/) (recommended -- keeps the tool isolated)

```bash
pipx install stonks-cli
```

### [uv](https://docs.astral.sh/uv/)

```bash
uv tool install stonks-cli
```

## Portfolio configuration

Your portfolio is a YAML file, `~/.config/stonks/portfolio.yaml` by default.
The `add`, `add-cash` and `watchlist` commands create and update it, or you
can write it by hand:

```yaml
portfolio:
  base_currency: USD      # currency of the TOTAL row
  positions:
    - symbol: AAPL
      quantity: 10
      avg_cost: 150.00
    - symbol: ASML.AS     # Yahoo Finance ticker; .AS is Euronext Amsterdam
      quantity: 5
      avg_cost: 680.00
      currency: EUR
  cash:
    - currency: USD
      amount: 1000.00
  watchlist:
    - symbol: TSLA
```

See [docs/portfolio.md](docs/portfolio.md) for every field,
[docs/symbols.md](docs/symbols.md) for exchange suffixes and crypto, and
[docs/bonds.md](docs/bonds.md) for individual bonds.

---

## Usage

```bash
stonks                       # open the dashboard
stonks show                  # print the portfolio and exit
stonks add AAPL 10 150.00    # buy 10 shares at 150.00
stonks remove AAPL 5         # sell 5 of them
stonks add-cash USD 5000     # deposit cash
stonks watchlist add TSLA    # track a symbol you do not hold
stonks -p work show          # use ~/.config/stonks/work.yaml
```

See [docs/commands.md](docs/commands.md) for every command and option,
including JSON output, broker import and `stonks doctor`.

---

## Dashboard

### Columns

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

Both daily change columns show `--` for closed-session tickers (CLS).

A bold **TOTAL** row stays pinned to the bottom of the table, whatever the
sort order. It converts all positions and cash to the portfolio's base
currency (shown in its Exchange column) using live forex rates:

| Column         | TOTAL row shows                                                   |
| -------------- | ----------------------------------------------------------------- |
| Daily Chg      | Today's value change of all positions (`--` when markets closed)  |
| Daily Chg %    | Daily Chg as a percentage of yesterday's value (incl. cash)       |
| Mkt Value      | Market value of all positions plus cash balances                  |
| Unrealized P&L | Sum of unrealized P&L across positions                            |

Qty, Avg Cost and Last Price show `--` in the TOTAL row. A total also shows `--`
while a price or forex rate it needs is missing.

Watchlist rows are dimmed and only show Instrument, Exchange, Last Price, and
Daily Chg columns -- all other columns display `--`.

Column widths are distributed proportionally and reflow automatically when
the terminal is resized.

### Session labels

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

### Keyboard shortcuts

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
| `l`     | Open the log viewer                                 |
| `q`     | Quit                                                |

Column headers are clickable -- click once to sort ascending, again to sort
descending.

---

## News feed

Press **`n`** from the dashboard to toggle the news feed panel. It shows the
most recent headlines across all your portfolio symbols and watchlist items,
sourced from Yahoo Finance. Articles older than 3 days are filtered out
automatically.

Each row shows the publication time, symbol, headline, and source. Click a
headline to open it in your browser.

---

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

---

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

---

## Stock detail screen

Press **Enter** on any equity or watchlist row to open a full-screen detail
view. Press **Escape** or **Q** to return to the dashboard.

On a bond row, **Enter** or **f** opens a bond view instead. It shows the
terms, the price source, the yield to maturity, and the clean value, accrued
interest and market value. See [docs/bonds.md](docs/bonds.md).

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

---

## Logging

stonks-cli writes structured log messages to a platform-specific file:

| Platform | Path                                    |
| -------- | --------------------------------------- |
| Linux    | `~/.local/state/stonks/log/stonks.log`  |
| macOS    | `~/Library/Logs/stonks/stonks.log`      |
| Windows  | `%LOCALAPPDATA%\stonks\Logs\stonks.log` |

The default verbosity is `WARNING` (only warnings and errors are recorded).
Use `--log-level` to capture more detail:

```bash
# Capture all debug output
stonks --log-level DEBUG

# Capture info and above
stonks --log-level INFO dashboard --refresh 30
```

Log entries follow the format:

```text
YYYY-MM-DDTHH:MM:SS  LEVEL     logger_name  message
```

---

## Running with Docker

### Build the image

```bash
docker build -t stonks .
```

### Run the container

```bash
docker run --rm -it \
  -v ~/.config/stonks:/data:ro \
  stonks --portfolio /data/portfolio.yaml dashboard
```

The `-v` flag bind-mounts a local directory into the container at `/data`.
`~/.config/stonks` is where stonks keeps `portfolio.yaml` by default on Linux;
replace it with the directory that holds your own portfolio file. To try the
app without a portfolio, run `docker run --rm -it stonks demo`.

Drop `:ro` if you want `add` / `remove` commands to persist changes back to
the host. Mount the directory, not the file itself: changes are saved by
writing a temporary file next to the portfolio and renaming it over the old
one, which fails on a file that is itself a mount point.

The container runs as user `stonks` (uid 1000). If your host user has a
different uid and you mount a directory read-write, run as your own user so
saved files keep your ownership:

```bash
docker run --rm -it --user "$(id -u):$(id -g)" -e HOME=/tmp \
  -v ~/.config/stonks:/data \
  stonks --portfolio /data/portfolio.yaml add AAPL 1 150
```

`HOME=/tmp` gives the log file a writable location, since that uid has no
home directory in the image.

---

## Backtesting

Press **`b`** from the dashboard to open the backtest configuration form.
Backtesting simulates how your portfolio's current allocation would have
performed over a historical period, compared against a benchmark index.

### Configuration

| Field            | Default | Description                                           |
| ---------------- | ------- | ----------------------------------------------------- |
| Benchmark Symbol | `SPY`   | Ticker to compare against (e.g. `SPY`, `QQQ`, `VT`)   |
| Starting Amount  | `10000` | Initial investment amount in USD                      |
| Start Year       | `2010`  | First year of the simulation                          |
| End Year         | current | Last year of the simulation                           |
| Yearly Cashflows | `0`     | Additional amount contributed each year               |
| Rebalancing      | none    | `none`, `monthly`, or `annual` rebalancing strategy   |
| Skip unavailable | on      | Skip positions without historical data for the period |

The portfolio's current allocation weights are held constant throughout the
simulation. Historical prices are fetched from Yahoo Finance.

### Results

The backtest results screen displays:

- **Portfolio Growth chart** -- cumulative value of the portfolio vs. the
  benchmark over the full period
- **Annual Returns chart** -- side-by-side grouped bar chart showing yearly
  returns for the portfolio and benchmark, with annotated values
- **Summary statistics** -- CAGR, max drawdown, Sharpe ratio, best/worst year,
  and final portfolio value for both the portfolio and the benchmark

If any position symbols lack historical data for the requested start year and
**Skip unavailable** is unchecked, an error message is shown with the earliest
available date for each symbol. When the checkbox is enabled (the default),
those positions are excluded automatically and their weights are redistributed
among the remaining symbols. Skipped positions are listed at the top of the
results screen. The benchmark symbol is always required regardless of this
setting.

Press **Escape** or **Q** to return to the dashboard.

---

## Market analysis

![stonks](docs/assets/stonks.png)

Looks bullish.

## Contributing

Contributions are welcome! Please read [CONTRIBUTING.md](CONTRIBUTING.md) for
development setup, coding style, commit message conventions, and the pull
request workflow.

For the release process, see [RELEASING.md](RELEASING.md).

---

## License

MIT License. See [LICENSE](LICENSE) for details.
