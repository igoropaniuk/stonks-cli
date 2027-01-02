# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.8.0] - 2027-01-02

### Added

- `stonks serve` shows the dashboard in a web browser (the `serve` extra:
  `pipx install 'stonks-cli[serve]'`). It is read-only unless started with
  `--allow-edits` and listens on `127.0.0.1` unless given `--host`; it has
  no authentication, so a reverse proxy adds it, but it only answers its
  own page, so other websites cannot read it. News links open in the
  browser.
- `stonks dashboard --read-only` opens the dashboard for viewing only:
  adding, editing and removing are disabled and the portfolio files are
  never written.
- Python 3.15 support.
- Wide view in the dashboard: press `c` to add Base Value (market value in
  the base currency), P&L % and Weight columns; `stonks show --wide` prints
  them too.
- `stonks show --json` rows carry the same values as `market_value_base`,
  `unrealized_pnl_pct` and `weight_pct`, and the totals
  `unrealized_pnl_pct`.
- `stonks show --json` prints the snapshot as JSON: raw prices, values and
  totals per portfolio, with `null` for anything the table shows as `N/A`.
- `stonks detail SYMBOL --json` prints the financial summary, returns,
  earnings, analyst ratings and statistics as raw numbers.
- `stonks feed SYMBOL --json` prints the headlines with their source,
  link and publication time in UTC.
- Portfolio history chart: press `g` on the TOTAL row to see what the
  current holdings were worth on each day over the last 1M to 5Y (`+`/`-`
  change the range), against a cost-basis line, with a summary of the
  change, high, low and maximum drawdown.

### Changed

- The README is cut down to installation and a quick start. The reference
  material (portfolio file, ticker symbols, bonds, commands, JSON output,
  dashboard, backtesting, Docker, logging) moved to pages in `docs/`.
- The dashboard's separate "Total" line is replaced by a bold TOTAL row
  pinned to the bottom of each portfolio table.  Besides market value it
  now shows today's value change (Daily Chg and Daily Chg %) and the total
  unrealized P&L, all in the base currency.
- `stonks show` ends with the same TOTAL row as the dashboard instead of
  a market-value-only Total line, so both views agree.
- `stonks show` prints every row with the same text as the dashboard:
  watchlist and cash rows show `--` instead of `-` for columns that do not
  apply, and cash rows read `EUR` / `Cash` instead of `EUR Cash` / `-`.
- Requires yfinance 1.9 or newer, which fetches ticker news through Yahoo's
  current API again.
- Internal refactor: `app.py` split into `widgets.py` (portfolio table, news
  feed, footer), `actions.py` (the add, edit, remove, chart, backtest and
  detail flows) and the app itself, which keeps layout and refresh.

### Fixed

- The candle chart no longer mixes candles of two zoom levels when you zoom
  while it is still loading earlier or later candles.
- A holding added in the dashboard while prices are refreshing is priced
  as soon as that refresh ends, instead of at the next refresh, and the
  refresh no longer reads the portfolios while they are being edited.
- A portfolio whose market value cannot be computed (for example a bond
  with an unusable price) shows `--` in the TOTAL row and the weights
  instead of `inf` or `nan`.
- The candle chart and the detail screen show London, Johannesburg and
  Tel Aviv prices in pounds, rand and shekels, as the dashboard does,
  instead of pence, cents and agorot.
- The portfolio history chart converts currencies quoted only against USD
  (such as UAH) through USD, as the dashboard does, instead of leaving
  them out.
- `stonks doctor` checks crypto the way the dashboard prices it,
  CoinGecko and then Yahoo, instead of failing a coin only Yahoo prices.
- A `BASE-USD` symbol without an asset type in the portfolio file is
  priced as crypto everywhere, as `stonks add` already tags it.
- `stonks add --currency " "` no longer writes an empty currency that
  stops the portfolio file from loading, and `--asset-type Crypto` is
  stored lowercased, so the coin is priced through CoinGecko.
- Topping up a position from the dashboard no longer clears its crypto
  tag and coin ID; a new crypto position added there is tagged and gets
  its coin ID like one added with `stonks add`.
- `stonks watchlist add BTC-USD` tags the symbol as crypto, like
  `stonks add`.
- Crypto prices no longer open a new CoinGecko connection pool on every
  refresh; one is shared for the whole session.
- A zero price from Yahoo or CoinGecko now counts as missing instead of
  showing as a 100% loss: the next source is tried (Yahoo's daily price
  after its minute bars, Yahoo after CoinGecko), and the row shows N/A
  only when none has a price.
- The candle chart no longer shows `Bid: 0.00` and a spread equal to the
  ask when Yahoo reports no bid, as it does outside market hours.
- The log no longer grows by megabytes a day. stonks-cli stopped using
  yfinance's deprecated `fast_info`, whose warning was logged on every
  fetch; repeats of the same yfinance error or library warning are logged
  only at `DEBUG`; and failed news requests are logged as one line instead
  of a full traceback.
- The EPS table in the detail view no longer stops after the first quarter
  when Yahoo leaves a column, such as the EPS difference, out of the
  earnings history.
- The dashboard no longer drops a bracketed part of an instrument label,
  such as `[@AUCTION]` in `T-BILL [@AUCTION]`: cells were read as markup.
- News feed empty again: Yahoo's ticker news endpoint started returning an
  error page, and the resulting "YAHOO! FINANCE IS CURRENTLY DOWN" error
  skipped the search fallback.  A failing ticker news request now falls
  back to search like an empty one.
- Symbols whose ticker news holds only articles older than three days now
  fall back to search too, instead of showing no news.
- The TUI no longer crashes with "Too many open files" after running for
  days.  yfinance created a new connection for every request, and price and
  news refreshes ran on new threads each time, so every refresh left
  sockets and cache files open until Python's garbage collector ran.  All
  yfinance calls now share one session and refreshes reuse their threads.

## [0.7.0] - 2026-10-29

### Added

- `stonks watchlist add|remove|list` commands so the watchlist can be managed
  from the shell instead of only through the TUI or by editing the YAML file.
  `add` accepts `--asset-type` and `--external-id` for crypto routing.
- `stonks set name NAME` (or `--clear`) and `stonks set base-currency CODE`
  to change portfolio settings from the CLI.
- Bond positions. A `bond` block in the YAML (maturity, coupon, optional
  CUSIP, face value, frequency and manual price) values the position as
  face value x clean price plus accrued interest.  U.S. Treasuries are
  priced daily from Treasury FedInvest by CUSIP, falling back to a model
  price from the Treasury par yield curve; other bonds use a manual price.
  The Exchange column shows the price source.
- TUI support for bonds: choosing the "Bond" asset type in the add/edit form
  reveals the bond fields, and `f` / Enter on a bond opens a detail view
  with terms, price source, yield to maturity and a value breakdown.
- `stonks add` and `stonks remove` accept fractional quantities
  (`stonks add BTC-USD 0.5 60000`). `add` tags `BASE-USD` symbols as
  crypto, fills in the CoinGecko coin ID when the bundled map knows it
  unambiguously, and takes `--currency`, `--asset-type` and
  `--external-id`.

### Changed

- Commands that modify a portfolio (`add`, `remove`, `add-cash`,
  `remove-cash`, `watchlist add|remove`, `set`, `import`) now exit with an
  error when more than one `-p` flag is given, instead of silently writing
  to the first portfolio only.
- A corrupt portfolio file now produces a one-line error from the mutating
  commands rather than a traceback.
- Backtests skip bond positions and list them under "Skipped (no historical
  data)".
- Requires yfinance 1.7 or newer and rich 15; pandas is now a declared
  dependency. Python 3.13 and 3.14 are tested in CI.
- Python warnings (such as pandas deprecations raised inside yfinance) are
  written to the log file instead of the terminal.
- The Docker image is built on Python 3.14, installs the exact versions in
  `uv.lock` and runs as user `stonks` (uid 1000). Mount the directory that
  holds your portfolio, not the file itself: saving through a single-file
  mount fails with "Device or resource busy".

### Removed

- The AI chat screen (`c` in the dashboard), its `stonks doctor` check
  and the `openai` dependency. `OPENAI_API_KEY`, `OPENAI_MODEL` and
  `OPENAI_BASE_URL` are no longer read.

### Fixed

- A lowercase `currency` on a position no longer blanks the row and the
  portfolio total; position currencies are normalised like cash ones.
- Share classes with a dash (`BRK-B`, `BF-B`) are no longer treated as
  crypto: they get their real exchange label and market session.
- London tickers quoted in pence (and Johannesburg cents, Tel Aviv agorot)
  are converted to the major unit, so a `.L` position in GBP is no longer
  valued 100 times too high.
- Crypto symbols CoinGecko cannot price now fall back to yfinance per
  symbol instead of silently disappearing.
- Forex rates for minor currencies against a non-USD base can be crossed
  through USD; unresolved currencies and yfinance download failures are
  now written to the log file.
- Portfolio files are written atomically, and the TUI no longer overwrites
  edits made with the CLI (or an editor) while it was open: it reloads the
  file and asks you to repeat the edit.
- `stonks import ibkr` merges rows for the same symbol (e.g. one stock held
  in two accounts) into one position with a weighted average cost, instead
  of writing a file that cannot be loaded.
- News headlines and error messages containing square brackets are shown
  verbatim instead of being parsed as markup (a headline starting with
  `[Update]` lost that word).
- The news panel and `stonks feed` show headlines again. Yahoo retired the
  endpoint yfinance used for news, so stonks falls back to Yahoo's search
  API; it has little news for non-US listings.

## [0.6.4] - 2026-05-29

### Added

- Aggregate `Total (<base>)` label in the footer summed across all
  portfolios loaded with `-p`, so users splitting their holdings across
  work / personal / crypto files now see overall wealth at a glance
  without manual addition.

### Fixed

- Minor currencies like `UAH` against a non-USD base no longer drop out
  of the table and the aggregate total when Yahoo only publishes the
  inverse pair (e.g. `EURUAH=X` exists but `UAHEUR=X` doesn't).
- Clicking a news link no longer dumps the browser's GL / GPU warnings
  onto the TUI on systems with non-standard GPU stacks; the browser is
  now launched with its stdio detached.
- US tickers are correctly tagged `CLS` instead of `STALE` on market
  holidays such as Memorial Day -- the calendar check was silently
  falling back to a weekend-only test and missing holidays.

## [0.6.3] - 2026-04-25

### Added

- New `STALE` session label and badge for prices that the upstream data
  source is serving from a prior trading day while the exchange should
  be trading live.  Affected rows render `--` for the daily change
  rather than a misleading `0.00`, and the Last Price column shows a
  `STALE` badge so the value is clearly flagged as non-live.

### Fixed

- Non-US tickers (e.g. `CHIP.PA`, `VUAA.L`, `IBCJ.DE`) no longer show a
  spurious `0.00` daily change during European morning hours.  Yahoo's
  one-day batch endpoint silently drops those tickers when today's bar
  hasn't been published yet; the fetcher now uses a 5-day window and
  flags the returned prior-day bar as `STALE`.
- NYSE / NASDAQ pre- and post-market windows are now bounded by the
  real 04:00 / 20:00 ET hours, so viewing the app in the dead of night
  no longer labels US rows as `STALE`; they correctly render `CLS`
  instead.
- Price history charts no longer fail to plot when yfinance occasionally
  returns `NaN` / `inf` values mid-series.

### Changed

- `yfinance` dependency pinned to `>=1.3.0,<2` (was `>=1.2.0,<2`).

## [0.6.2] - 2026-04-15

### Fixed

- `stonks doctor` no longer fails on clean installs: replaced the
  `packaging.version` import (not a declared dependency) with an inline
  tuple-based version comparison.

## [0.6.1] - 2026-04-14

### Added

- `stonks doctor` command: run environment health checks before opening the
  TUI. Verifies Python version, installed version vs. latest PyPI release,
  portfolio file integrity, yfinance and CoinGecko API connectivity, live
  forex rates, NYSE calendar availability, and each portfolio symbol.
  Reports OK / WARN / FAIL per check; exits with code 1 if any hard check
  fails. Supports multiple `-p` flags to check several portfolios at once.
- Homebrew installation: `stonks-cli` is now available via
  `brew tap igoropaniuk/tap && brew install stonks-cli`.

### Fixed

- Images and links in the PyPI package description now use absolute GitHub
  URLs so they render correctly on the project page.
- `make_release.sh` resumability: `--from-step N` skips already-completed
  steps; `--skip-checks` bypasses working-tree and branch guards for
  hotfix releases.

## [0.6.0] - 2026-04-12

### Added

- Portfolio backtesting: press `b` on any portfolio to simulate its historical
  growth against a benchmark (default: SPY), with configurable start year,
  initial amount, annual cashflows, and rebalancing strategy. Backtest
  results screen shows CAGR, Sharpe ratio, max drawdown, best/worst
  year, and an annual returns chart for both the portfolio and benchmark.

### Changed

- Build tooling migrated from Poetry to `uv`; a `Makefile` now provides
  unified targets (`make check`, `make test`, `make format`) used by CI,
  pre-commit hooks, and local development alike.
- Internal refactoring
- Public API cleanup: leading underscores removed from cross-module types and
  screen classes (`RowMeta`, `TuiRowData`, `to_tui_rows`, `ROW_KIND_LABELS`,
  form screen classes).

## [0.5.0] - 2026-04-05

### Added

- `stonks demo` command: launches the TUI with a sample portfolio created in
  the system temporary directory; the default portfolio is never touched.
- `stonks import ibkr` command: bulk-import positions from an Interactive
  Brokers Flex Query CSV export (multi-section and plain CSV formats
  supported).
- News feed panel in the dashboard (`n` to toggle) with per-symbol headlines
  sourced from Yahoo Finance.
- `stonks feed SYMBOL` command: print latest news articles to stdout.
- `stonks detail SYMBOL` command: print a financial summary to stdout.
- AI chat screen (`c` key) backed by OpenAI with portfolio and news context.
- Interactive candlestick chart screen (`g` key on any equity or watchlist
  row): zoomable OHLC chart with pre/post-market session badges, bid/ask
  overlay, and automatic history prefetch when scrolling to the edges.
- `f` key in the dashboard opens the stock detail screen for the selected row
  (same as pressing Enter, now also available without leaving the keyboard row).
- Absolute daily price change column ("Daily Chg") displayed alongside the
  percentage column ("Daily Chg %"); both are suppressed for closed-session
  tickers.
- Dashboard table columns now stretch to fill the full terminal width and
  reflow proportionally on every resize; horizontal scrolling eliminated.
- Empty portfolios now open the TUI and show "No positions yet.
  Press 'a' to add your first position." instead of exiting immediately.
- Adding a position via the TUI now triggers an immediate market data refresh
  so the new symbol's price appears without waiting for the next interval.
- Form dialogs (add/edit position, watchlist, cash) now confirm on Enter and
  auto-focus the first actionable widget when opened.

### Fixed

- Detail screen (`stonks detail` / row selection in TUI) now shows its own
  footer bindings only; dashboard bindings (a, e, r, l, n, c) no longer
  bleed through. Same fix applied to the log viewer and chat screens.
- Detail screen footer now shows scroll bindings (up/down/pageup/pagedown).
- Cash position order is now preserved when editing an existing cash entry.

### Changed

- Internal refactor: shared helpers (`helpers.py`) and cross-module messages
  (`messages.py`) extracted; `table_rows.py` and `table_columns.py`
  consolidated into `portfolio_table.py`.
- Column weight definition (`TABLE_COL_WEIGHTS`) moved to `portfolio_table.py`
  alongside `TABLE_COLUMNS` so all table schema lives in one place.

## [0.4.2] - 2026-03-30

### Fixed

- Detail screen charts now show period-appropriate x-axis labels (days for
  1 Day, months for 1 Month, years for 5 Years) and rounded y-axis ticks.
- `stonks show` now correctly displays the session badge (PRE/AH/CLS) next
  to the last price.
- `q` key in the detail screen now closes the view even when a scroll widget
  has focus.
- Multi-portfolio dashboard layout no longer clips rows at the bottom.
- Detail screen no longer crashes when a background data fetch completes
  after the screen has already been dismissed.

### Changed

- Large internal refactor: `fetcher.py` split into focused modules
  (`crypto_fetcher.py`, `stock_detail.py`, `exchanges.py`, `market.py`)
  for easier navigation and testing.
- `app.py` action handlers extracted into dedicated helper modules; form
  dialogs moved to `forms.py`.
- Shared view-model layer introduced so the TUI dashboard and `stonks show`
  command build rows from the same data source.
- Market session constants replaced with a `Session` enum used consistently
  across the fetcher, TUI, and CLI.
- All market-data passed around as a single `MarketSnapshot` object instead
  of several separate dictionaries.

## [0.4.1] - 2026-03-28

### Added

- **Error status bar in the TUI** -- add and edit operations now surface
  validation and duplicate-entry errors in a dedicated error bar below the
  status line. The bar is hidden by default and cleared automatically after
  a subsequent successful operation.

### Fixed

- Price refresh exceptions (e.g. network errors in `build_market_snapshot`)
  are now caught in the worker thread, logged at ERROR level with a full
  traceback, and shown to the user via the error bar instead of being
  silently swallowed.
- CLI `add` and `add-cash` commands now raise a clean `ClickException` on
  an internal lookup failure instead of crashing with a raw `AssertionError`
  traceback.
- CoinGecko coin-list cache (`_cg_symbol_to_id`) is now guarded with a
  `threading.Lock` using double-checked locking, preventing a race condition
  when two refresh threads start simultaneously.
- `PackageNotFoundError` from `importlib.metadata.version()` is handled in
  `__init__.py`; source checkouts without installed package metadata now fall
  back to `"0.0.0.dev"` instead of making the package unimportable.

## [0.4.0] - 2026-03-27

### Added

- **`stonks show` command** -- one-shot portfolio snapshot with live prices
  printed to stdout; supports multi-portfolio headers, session badges
  (PRE/AH/CLS), Daily chg, and a Total line in the base currency.
  Contributed by @MrCry0.
- **Cryptocurrency support** -- positions and watchlist items with
  `asset_type: crypto` are priced via the CoinGecko public API (no key
  required). New `asset_type` and `external_id` fields on positions and
  watchlist entries; a bundled 11 000+ entry coin map covers most symbols
  without a runtime API call. Set `COINGECKO_DEMO_API_KEY` for higher rate
  limits.
- **Daily % change column** -- shows intraday gain/loss vs. the previous
  close for every position and watchlist row; green for gains, red for
  losses; suppressed (`--`) for closed sessions.
- **Log viewer screen** -- press `L` in the dashboard to open the current
  log file in a full-screen TUI view without leaving the app.
- **`--log-level` CLI option** -- control logging verbosity at startup
  (`DEBUG`, `INFO`, `WARNING`, `ERROR`; default: `WARNING`).
- **Per-process log file** -- each `stonks` instance writes to
  `stonks.<pid>.log` in the platform log directory so concurrent instances
  never contend on the same file. Files older than 30 days are removed
  automatically at startup.
- `asset_type` dropdown and `external_id` input added to the Add/Edit
  position and watchlist forms in the TUI.

### Fixed

- `CLS` session label now shown correctly for non-trading tickers (e.g.
  crypto outside market hours); daily change is suppressed for closed
  sessions instead of showing a stale value.
- `TypeError` in `fetch_previous_closes` caused by mixing tz-aware and
  tz-naive datetime objects when building the lookback window.
- Watchlist and position rows are now correctly distinguished in the
  edit/remove TUI handlers.
- Log messages in the fetcher reformatted for improved readability
  (symbols logged without extra quoting, list reprs replaced with joined
  strings).

## [0.3.1] - 2026-03-23

### Fixed

- Dashboard can now open successfully for portfolios that contain only
  watchlist items and no held positions.
- Default dashboard refresh interval increased to 60 seconds to reduce
  unnecessary polling and lower the risk of hitting upstream rate limits.
- Non-ASCII typographic symbols introduced by editors or copied rich text were
  replaced with ASCII-safe equivalents across repository text and UI strings.

### Changed

- CI and pre-commit now run a Unicode normalization check that flags common
  LLM-style non-ASCII symbols and invisible whitespace before changes are
  accepted.

## [0.3.0] - 2026-03-19

### Added

- **Stock detail screen**: press Enter on an equity row to open a full-screen
  detail view for the selected ticker, showing:
  - Performance overview (YTD, 1Y, 3Y, 5Y trailing returns vs S&P 500)
  - Price charts for multiple periods (1 Day, 1 Month, 1 Year, 5 Years)
  - Financial summary (Previous Close, Open, Bid/Ask, Day's Range, 52-Week
    Range, Volume, Market Cap, P/E, EPS, Earnings Date, Dividend, etc.)
  - Earnings trends: EPS actual vs estimate bar chart with next-quarter
    estimate, and Revenue vs Net Income quarterly chart
  - Analyst insights: price targets, recommendation key, and stacked bar chart
    of analyst recommendations by month
  - Statistics: valuation measures and financial highlights
- Full company/fund name displayed below the detail screen header.
- `textual-plotext` dependency for terminal-native line and bar charts.
- **Watchlist support**: new `watchlist` section in the portfolio YAML for
  tracking tickers without holdings. Watchlist rows appear in the dashboard
  with dimmed styling, show live prices only, and are excluded from the
  portfolio total.
- Add/edit/remove watchlist items via `a`/`e`/`r` keyboard shortcuts with a
  symbol-only form dialog.

### Fixed

- Cursor position preserved after table refresh.
- Currency preserved when adding shares to an existing position.
- **macOS "Too many open files" crash**: `yf.download()` internally spawns
  thread-pool workers that leak `curl_cffi` HTTP sessions. All download calls
  now pass `threads=False` to reuse a single session, a non-blocking lock
  prevents overlapping refresh cycles, and the exchange-name worker pool is
  reduced from 8 to 2.

### Changed

- Column headers are now clickable to sort rows.
- Add/edit/remove positions via keyboard shortcuts (a/e/r).
- Tab shortcut shown in the footer status bar.

## [0.2.1] - 2026-03-16

### Fixed

- Non-US tickers (e.g. `6758.T`, `7203.T`) always showing no session label
  despite being outside trading hours. `fetch_extended_prices` now derives the
  session from the current wall-clock time via `current_session()` rather than
  the yfinance bar timestamp, which is always within regular hours for exchanges
  that have no extended-hours data.
- `TypeError: 'NoneType' object is not subscriptable` crash when fetching
  prices for illiquid or delisted tickers (e.g. `KSG.WA`) via the individual
  fallback path. `TypeError` is now caught alongside `ValueError`, `KeyError`,
  and `AttributeError` in `fetch_price_single`.
- Unhandled crash in `fetch_extended_prices` when the batch contains a mix of
  equity and forex tickers. `yf.download()` internally calls `pd.concat()`,
  which raises `ValueError` (or `TypeError`) when tz-aware daily forex bars
  are concatenated with tz-naive minute equity bars. The exception is now
  caught so the fetch falls back gracefully to the tier-2/tier-3 paths.
- Non-US tickers (e.g. `6758.T`, `IWDA.AS`) incorrectly showing `PRE` or
  `AH` outside trading hours. Non-US exchanges do not offer extended-hours
  trading via yfinance, so `current_session()` now returns `CLS` whenever
  the wall-clock time falls outside regular session hours for any exchange
  that does not have `extended_hours` enabled. Only US exchanges (NASDAQ,
  NYSE, Arca, CBOE, OTC) retain the `PRE`/`AH` labels.

## [0.2.0] - 2026-03-16

### Added

- Dashboard is now the default command: running `stonks` without a subcommand
  opens the TUI automatically.
- First-run bootstrapping: if `~/.config/stonks/` contains no `.yaml` files, a
  sample portfolio is created automatically so the dashboard is usable
  immediately after installation.
- Exchange column in the portfolio table shows the exchange name derived from
  the ticker suffix (e.g. `NYSE/NASDAQ`, `Euronext Amsterdam`, `Crypto`).
- Holiday-aware exchange open/closed detection using `exchange-calendars`.
- Extended-hours session labels in the Last Price column: `PRE` (pre-market),
  `AH` (after-hours), `CLS` (closed).
- `--version` / `-V` flag.
- Codecov coverage reporting in CI.

### Changed

- Portfolio total shows `N/A` instead of a partial sum when any position price
  or required forex rate is unavailable.
- "Obtaining market data..." message moved to a dedicated status bar above the
  footer.
- yfinance minimum version bumped to `^1.2.0`.

### Fixed

- Sporadic `RuntimeError: dictionary changed size during iteration` crash caused
  by yfinance's internal worker threads mutating shared state during iteration.
  Each `yf.download()` call is now wrapped in `try/except RuntimeError`; on a
  collision the refresh cycle is skipped silently and retried on the next
  interval.
- European and illiquid tickers (e.g. `VUAA.L`, `IWDA.AS`, `CHIP.PA`) showing
  `N/A` in the dashboard. A three-tier price fetch pipeline was introduced:
  1-minute extended-hours batch -> daily batch fallback -> individual
  `yf.Ticker.fast_info` lookup, which bypasses cross-exchange DataFrame
  alignment issues entirely.
- Stocks outside regular trading hours (e.g. IBM pre-market) incorrectly showing
  `CLS` instead of `PRE` or `AH`. The session gate now uses a calendar-aware
  trading-day check (`_is_trading_day`) rather than `_is_exchange_open`, so the
  bar timestamp is always evaluated against the correct session window.
- Symbols resolved via the daily-batch or individual fallback paths showing no
  session label in the dashboard. They now call `current_session()`, which
  derives the correct label (`PRE`, `AH`, `CLS`, or regular) from the current
  wall-clock time.

## [0.1.0] - 2026-03-13

### Added

- Support for multiple portfolios
- Cash position support via `add-cash` / `remove-cash` commands
- Configurable total portfolio currency via YAML
- Pre-market and after-hours pricing surfaced in the dashboard
- Consolidated total across all portfolio currencies
- Configurable price refresh interval
- Interactive TUI dashboard (`dashboard` command)
- Portfolio management exposed through a CLI
- Live market price fetching to value the portfolio
- Persistent portfolio positions across CLI sessions
- Dockerfile for containerised deployment
- Pending status display while initial prices are loading
- Dataclasses for `Position` and `Portfolio`
- CI workflows: sanity checks, conventional commits check, markdown linter
- Pre-commit hooks configuration
- Development tools and CI check script

### Fixed

- Guard against worker callback firing after app teardown

### Changed

- Renamed `show` command to `dashboard`

[Unreleased]: https://github.com/igoropaniuk/stonks-cli/compare/v0.8.0...HEAD
[0.8.0]: https://github.com/igoropaniuk/stonks-cli/compare/v0.7.0...v0.8.0
[0.7.0]: https://github.com/igoropaniuk/stonks-cli/compare/v0.6.4...v0.7.0
[0.6.4]: https://github.com/igoropaniuk/stonks-cli/compare/v0.6.3...v0.6.4
[0.6.3]: https://github.com/igoropaniuk/stonks-cli/compare/v0.6.2...v0.6.3
[0.6.2]: https://github.com/igoropaniuk/stonks-cli/compare/v0.6.1...v0.6.2
[0.6.1]: https://github.com/igoropaniuk/stonks-cli/compare/v0.6.0...v0.6.1
[0.6.0]: https://github.com/igoropaniuk/stonks-cli/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/igoropaniuk/stonks-cli/compare/v0.4.2...v0.5.0
[0.4.2]: https://github.com/igoropaniuk/stonks-cli/compare/v0.4.1...v0.4.2
[0.4.1]: https://github.com/igoropaniuk/stonks-cli/compare/v0.4.0...v0.4.1
[0.4.0]: https://github.com/igoropaniuk/stonks-cli/compare/v0.3.1...v0.4.0
[0.3.1]: https://github.com/igoropaniuk/stonks-cli/compare/v0.3.0...v0.3.1
[0.3.0]: https://github.com/igoropaniuk/stonks-cli/compare/v0.2.1...v0.3.0
[0.2.1]: https://github.com/igoropaniuk/stonks-cli/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/igoropaniuk/stonks-cli/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/igoropaniuk/stonks-cli/releases/tag/v0.1.0
