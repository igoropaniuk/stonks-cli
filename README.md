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
- [Documentation](#documentation)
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

## Documentation

- [Portfolio file](docs/portfolio.md) -- every field of the YAML file
- [Ticker symbols](docs/symbols.md) -- exchange suffixes and crypto
- [Bonds](docs/bonds.md) -- individual bonds and how they are priced
- [Commands](docs/commands.md) -- every command and option
- [JSON output](docs/json.md) -- `--json` for `show`, `detail` and `feed`
- [Dashboard](docs/dashboard.md) -- columns, shortcuts and screens
- [Backtesting](docs/backtesting.md) -- simulate the portfolio's history
- [Importing from Interactive Brokers](docs/import/interactive-brokers.md)
- [Running with Docker](docs/docker.md)
- [Logging](docs/logging.md) -- where the log file is and how to make it
  verbose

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
