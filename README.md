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

Run `stonks` to open the dashboard. Press `a` to add a position, `Enter`
for a stock's detail screen, `g` for its candlestick chart (or the
portfolio history on the TOTAL row), `n` for news, `b` to backtest and `q`
to quit.

See [docs/dashboard.md](docs/dashboard.md) for the columns, session labels,
every shortcut and each screen.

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
