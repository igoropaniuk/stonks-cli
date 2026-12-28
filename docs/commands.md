# Commands

```text
stonks [OPTIONS] COMMAND [ARGS]...

Options:
  -p, --portfolio PATH                    Portfolio YAML file or name
                                          (repeatable; default:
                                          ~/.config/stonks/portfolio.yaml)
  --log-level [DEBUG|INFO|WARNING|ERROR]  Log verbosity written to the log
                                          file  [default: WARNING]
  -V, --version                           Show the version and exit.
  --help                                  Show this message and exit.

Commands:
  add         Add QUANTITY shares of SYMBOL at PRICE to the portfolio.
  remove      Remove QUANTITY shares of SYMBOL from the portfolio.
  add-cash    Add AMOUNT of CURRENCY cash to the portfolio.
  remove-cash Remove AMOUNT of CURRENCY cash from the portfolio.
  watchlist   Manage symbols tracked for price only (subcommands: add, remove, list).
  set         Change portfolio settings (subcommands: name, base-currency).
  show        Print a snapshot of portfolio positions with current prices to stdout.
  dashboard   Display the current portfolio with live prices and P&L.
  serve       Serve the dashboard in a web browser (needs the 'serve' extra).
  list        List all portfolios in ~/.config/stonks/.
  demo        Launch the TUI with a sample portfolio (your portfolio is untouched).
  feed        Print the latest news headlines for a symbol to stdout.
  detail      Print a financial summary for a symbol to stdout.
  doctor      Run environment health checks.
  import      Import positions from a broker export (subcommands: ibkr).
```

`-p` may be repeated for the read-only commands (`show`, `dashboard`,
`doctor`, `watchlist list`) to work with several portfolios at once.
Commands that modify a portfolio (`add`, `remove`, `add-cash`, `remove-cash`,
`watchlist add`/`remove`, `set`, `import`) accept exactly one `-p` and exit
with an error if more are given.

## Quick snapshot (stdout)

Print the current portfolio state with live prices to stdout and exit:

```bash
# One-shot table output (no TUI)
stonks show

# With a specific portfolio
stonks -p work show

# Add the Base Value, P&L % and Weight columns
stonks show --wide
```

The output has the same columns and cell text as the dashboard (Instrument,
Exchange, Qty, Avg Cost, Last Price, Daily Chg, Daily Chg %, Mkt Value,
Unrealized P&L) plus the TOTAL row; `--wide` adds the columns of the
dashboard's wide view (Base Value, P&L %, Weight). Columns that do not
apply to a row, such as Qty on a watchlist row, show `--`.
Session badges (PRE/AH/CLS) are appended to the last price when applicable.
If a price cannot be fetched, `N/A` is shown instead.

## JSON output

`show`, `detail` and `feed` print JSON with `--json`, for scripts and tools
such as `jq`. See [JSON output](json.md) for the fields.

## Interactive dashboard (TUI)

Running `stonks` without a subcommand launches the dashboard automatically.
Prices refresh every **60 seconds** by default.

```bash
# Launch the TUI (dashboard is the default command)
stonks

# Equivalent -- explicit subcommand
stonks dashboard

# Refresh prices every 30 seconds instead
stonks dashboard --refresh 30

# View only: no adding, editing or removing
stonks dashboard --read-only

# Open two portfolios side by side
stonks -p personal -p work
```

`stonks serve` shows the same dashboard in a web browser; see
[Serving in a browser](serve.md).

## Add a position

```bash
# Add 10 shares of Apple at $150.00
stonks add AAPL 10 150.00

# Add a non-US stock (ASML on Euronext Amsterdam)
stonks add ASML.AS 5 680.00

# Add crypto: a BASE-USD symbol is tagged asset_type: crypto automatically.
# Fractional quantities are fine.
stonks add BTC-USD 0.5 60000.00

# The CoinGecko coin ID is filled in from the bundled map when the ticker is
# unambiguous; otherwise it is looked up via CoinGecko search at refresh time.
# To pin it (or set the currency / asset type) explicitly:
stonks add BTC-USD 0.5 60000.00 --external-id bitcoin
stonks add ASML.AS 5 680.00 --currency EUR --asset-type equity

# Use a named portfolio (resolves to ~/.config/stonks/work.yaml)
stonks -p work add NVDA 2 800.00
```

When a symbol is added a second time, the quantity is increased and the
average cost is recalculated as a weighted average automatically. The
currency stays as it was; `--asset-type` and `--external-id` replace the
stored values only when given. The dashboard's add form works the same way.

## Remove a position

```bash
# Remove 5 shares (partial close)
stonks remove AAPL 5

# Remove all shares (position deleted)
stonks remove AAPL 10
```

## Manage cash

```bash
# Deposit cash
stonks add-cash USD 5000.00
stonks add-cash EUR 2000.00

# Withdraw cash (partial)
stonks remove-cash USD 500.00

# Withdraw all remaining cash of a currency (position deleted)
stonks remove-cash EUR 2000.00
```

Cash is displayed in the dashboard below the stock positions and is included
in the total portfolio value converted to the base currency.

## Manage the watchlist

```bash
# Track a symbol without holding a position
stonks watchlist add TSLA

# Crypto: a BASE-USD symbol is tagged asset_type: crypto automatically, as
# with `add`; pin the coin ID when the ticker is ambiguous
stonks watchlist add LINK-USD --external-id chainlink

# Stop tracking a symbol
stonks watchlist remove TSLA

# Print the watchlist (works with several -p flags)
stonks watchlist list
```

Watchlist rows appear dimmed in the dashboard and are not counted in the
portfolio total.

## Portfolio settings

```bash
# Label shown in the dashboard and in multi-portfolio output
stonks -p work set name "Work account"
stonks -p work set name --clear

# Currency used for the Total line (three-letter ISO 4217 code)
stonks set base-currency EUR
```

## List portfolios

```bash
stonks list
```

Lists all `.yaml` files found in `~/.config/stonks/`.

## Importing positions

Positions can be bulk-imported from broker exports instead of being added one
by one.

| Broker              | Command                            | Guide                                                          |
| ------------------- | ---------------------------------- | -------------------------------------------------------------- |
| Interactive Brokers | `stonks import ibkr positions.csv` | [import/interactive-brokers.md](import/interactive-brokers.md) |

## Health checks (doctor)

Run `stonks doctor` to verify that the environment is configured correctly
before opening the TUI:

```bash
stonks doctor

# Check a specific portfolio
stonks -p work doctor

# Check multiple portfolios at once
stonks -p personal -p work doctor
```

Each check prints a coloured `OK`, `WARN`, or `FAIL` line. The command exits
with code `0` when everything passes and code `1` if any hard check fails.

| Check              | What it verifies                                                                    |
| ------------------ | ----------------------------------------------------------------------------------- |
| Python version     | Interpreter is 3.11 or newer                                                        |
| stonks-cli version | Installed version vs. latest PyPI release                                           |
| exchange-calendars | NYSE calendar loads and today's session is readable                                 |
| Portfolio file     | File exists and parses without errors; reports position/cash/watchlist counts       |
| yfinance           | Fetches AAPL `fast_info` as a live connectivity probe                               |
| CoinGecko          | Hits `/ping`; warns if `COINGECKO_DEMO_API_KEY` is unset                            |
| Forex rates        | Fetches a live EUR/USD rate via yfinance                                            |
| Symbol validation  | Probes each ticker in the portfolio; equity in parallel, crypto via CoinGecko batch |

Symbol validation is skipped for equity symbols when yfinance is unreachable,
and for crypto symbols when CoinGecko is unreachable, to avoid a flood of
redundant errors.
