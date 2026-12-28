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

![demo][demo-img]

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
- **JSON output** -- `--json` on `show`, `detail` and `feed` for scripts

## Installation

Requires Python 3.11 or newer.

```bash
pipx install stonks-cli        # recommended: keeps the tool isolated
uv tool install stonks-cli     # or with uv
pip install stonks-cli         # or with pip

# Homebrew (macOS / Linux)
brew tap igoropaniuk/tap
brew install stonks-cli
```

## Quick start

Try the dashboard with a sample portfolio; your own files are not touched:

```bash
stonks demo
```

Then build your own portfolio. It is saved to
`~/.config/stonks/portfolio.yaml`:

```bash
stonks add AAPL 10 150.00      # 10 shares at 150.00
stonks add ASML.AS 5 680.00    # Yahoo Finance tickers; .AS is Amsterdam
stonks add BTC-USD 0.5 60000   # crypto, priced via CoinGecko
stonks add-cash USD 5000
stonks watchlist add TSLA      # track a symbol you do not hold

stonks                         # open the dashboard
stonks show                    # or print a snapshot and exit
```

In the dashboard, press `a` to add a position, `Enter` for a stock's
detail screen, `g` for its candlestick chart, `n` for news, `b` to backtest
and `q` to quit.

The portfolio file is plain YAML, so you can also write it by hand:

```yaml
portfolio:
  base_currency: USD      # currency of the TOTAL row
  positions:
    - symbol: AAPL
      quantity: 10
      avg_cost: 150.00
    - symbol: ASML.AS
      quantity: 5
      avg_cost: 680.00
      currency: EUR
  cash:
    - currency: USD
      amount: 5000.00
  watchlist:
    - symbol: TSLA
```

Use `-p NAME` for another portfolio (`~/.config/stonks/NAME.yaml`), and
repeat it to show several side by side: `stonks -p personal -p work`.

## Documentation

- [Portfolio file][portfolio] -- every field of the YAML file
- [Ticker symbols][symbols] -- exchange suffixes and crypto
- [Bonds][bonds] -- individual bonds and how they are priced
- [Commands][commands] -- every command and option
- [JSON output][json] -- `--json` for `show`, `detail` and `feed`
- [Dashboard][dashboard] -- columns, shortcuts and screens
- [Serving in a browser][serve] -- `stonks serve`, read-only by default
- [Backtesting][backtesting] -- simulate the portfolio's history
- [Importing from Interactive Brokers][interactive-brokers]
- [Running with Docker][docker]
- [Logging][logging] -- where the log file is and how to make it
  verbose

## Market analysis

![stonks][stonks-img]

Looks bullish.

## Contributing

Contributions are welcome! Please read [CONTRIBUTING.md][contributing] for
development setup, coding style, commit message conventions, and the pull
request workflow.

For the release process, see [RELEASING.md][releasing].

## License

MIT License. See [LICENSE][license] for details.

[demo-img]: https://raw.githubusercontent.com/igoropaniuk/stonks-cli/main/docs/assets/demo.gif
[portfolio]: https://github.com/igoropaniuk/stonks-cli/blob/main/docs/portfolio.md
[symbols]: https://github.com/igoropaniuk/stonks-cli/blob/main/docs/symbols.md
[bonds]: https://github.com/igoropaniuk/stonks-cli/blob/main/docs/bonds.md
[commands]: https://github.com/igoropaniuk/stonks-cli/blob/main/docs/commands.md
[json]: https://github.com/igoropaniuk/stonks-cli/blob/main/docs/json.md
[dashboard]: https://github.com/igoropaniuk/stonks-cli/blob/main/docs/dashboard.md
[serve]: https://github.com/igoropaniuk/stonks-cli/blob/main/docs/serve.md
[backtesting]: https://github.com/igoropaniuk/stonks-cli/blob/main/docs/backtesting.md
[interactive-brokers]: https://github.com/igoropaniuk/stonks-cli/blob/main/docs/import/interactive-brokers.md
[docker]: https://github.com/igoropaniuk/stonks-cli/blob/main/docs/docker.md
[logging]: https://github.com/igoropaniuk/stonks-cli/blob/main/docs/logging.md
[stonks-img]: https://raw.githubusercontent.com/igoropaniuk/stonks-cli/main/docs/assets/stonks.png
[contributing]: https://github.com/igoropaniuk/stonks-cli/blob/main/CONTRIBUTING.md
[releasing]: https://github.com/igoropaniuk/stonks-cli/blob/main/RELEASING.md
[license]: https://github.com/igoropaniuk/stonks-cli/blob/main/LICENSE
