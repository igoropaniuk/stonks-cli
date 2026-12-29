# Architecture

This page is for contributors. It describes how the repository and the
`stonks_cli` package are organised, which module may use which, and how
data moves from Yahoo Finance, CoinGecko and the US Treasury to the
terminal and the dashboard. For using stonks, start with the
[README](../README.md); for the development workflow, see
[CONTRIBUTING](../CONTRIBUTING.md).

The figures are [Mermaid](https://mermaid.js.org/) diagrams, which
GitHub draws in place: edit them as text next to the code they
describe. Solid boxes are stonks code and dashed boxes are outside it.
Pink marks the Yahoo path, and in the layer diagram the layers that may
use Textual.

## Contents

- [Principles](#principles)
- [Repository organisation](#repository-organisation)
- [Layers](#layers)
- [Block diagram](#block-diagram)
- [Modules by layer](#modules-by-layer)
- [Main flows](#main-flows)
- [Data rules](#data-rules)
- [Threads in the dashboard](#threads-in-the-dashboard)
- [How the rules are enforced](#how-the-rules-are-enforced)
- [Where new code goes](#where-new-code-goes)

## Principles

- **One place per decision.** Asset class, field checks, price checks,
  currency conversion, exchange rates and portfolio totals are each
  decided by one function. Every view uses that function instead of
  repeating the logic.
- **Layers point down.** A module imports only its own layer or the
  layers below it. The two front ends, the terminal commands and the
  dashboard, are peers and never import each other.
- **The UI stops at the front ends.** Textual is used only by the entry
  points and the dashboard. Everything below runs, and is tested,
  without a UI.
- **One door per outside service.** Yahoo is reached only through
  `yahoo`, CoinGecko only through `crypto_fetcher`, the Treasury only
  through `bond_fetcher`, and portfolio files only through `storage`.
- **Unknown stays unknown.** A price, rate or total that cannot be
  computed is `None` and shows as `--`. It is never shown as zero.

## Repository organisation

```mermaid
---
config:
  theme: base
  themeVariables:
    fontFamily: "system-ui, -apple-system, Segoe UI, Helvetica, sans-serif"
    primaryColor: "#112d4a"
    primaryTextColor: "#ffffff"
    primaryBorderColor: "#8fd3ff"
    lineColor: "#5b8fb9"
    clusterBkg: "#0a2540"
    clusterBorder: "#6fa6cc"
    titleColor: "#8fd3ff"
    actorBkg: "#183c60"
    actorBorder: "#8fd3ff"
    actorTextColor: "#ffffff"
    actorLineColor: "#5b8fb9"
    signalColor: "#5b8fb9"
    signalTextColor: "#4a90c8"
    labelBoxBkgColor: "#5b8fb9"
    labelBoxBorderColor: "#5b8fb9"
    labelTextColor: "#ffffff"
    loopTextColor: "#4a90c8"
    noteBkgColor: "#5b8fb9"
    noteBorderColor: "#5b8fb9"
    noteTextColor: "#ffffff"
  sequence:
    actorMargin: 90
    mirrorActors: false
---
flowchart LR
    repo["<b>stonks-cli</b><br/>Python 3.11 to 3.15, MIT"]
    repo --> src["<b>src/stonks_cli</b><br/>the package, 52 modules"]
    repo --> tests["<b>tests</b><br/>pytest, no network"]
    repo --> docs["<b>docs</b><br/>user guides, this page"]
    repo --> build["<b>Build and release</b><br/>uv, hatchling"]
    repo --> ci["<b>.github/workflows</b><br/>CI on main and PRs"]
    repo --> notes["<b>Project notes</b><br/>repository root"]

    src --> src1["7 layers, see below"]
    src --> src2["data/: CoinGecko coin map,<br/>demo portfolio"]
    tests --> t1["one test file per module"]
    tests --> t2["helpers.py: app and<br/>snapshot builders"]
    tests --> t3["test_layers.py: layering"]
    docs --> d1["commands, dashboard, portfolio,
symbols, bonds, backtesting,
json, logging, serve, docker,
import/interactive-brokers"]
    build --> b1["pyproject.toml, uv.lock,<br/>Makefile, Dockerfile, config/"]
    build --> b2["scripts/make_release.sh,
scripts/check_unicode_symbols.sh"]
    ci --> c1["ci.yml: make check-all"]
    ci --> c2["commit-check.yml,<br/>markdown.yml"]
    notes --> n1["README, CHANGELOG,<br/>CONTRIBUTING, RELEASING"]

    classDef hi fill:#183c60,stroke:#8fd3ff,stroke-width:2px
    classDef pink fill:#2b2547,stroke:#ff5c8a,stroke-width:2px
    classDef ext fill:#0a2540,stroke:#6fa6cc,stroke-dasharray:5 4
    class repo,src hi
```

| Path | Holds |
| --- | --- |
| `src/stonks_cli/` | The package. Each module belongs to one [layer](#layers). |
| `src/stonks_cli/data/` | The CoinGecko coin list and the demo portfolio, shipped with the package. |
| `tests/` | One test file per module, `helpers.py` with shared builders, `conftest.py`, and `test_layers.py`. |
| `docs/` | User guides, one per feature. The README keeps only installation and the quick start. |
| `config/`, `Dockerfile` | The sample configuration and the container image. |
| `scripts/` | The release script and the ASCII check. |
| `.github/workflows/` | CI: `make check-all`, commit message checks, Markdown lint. |

## Layers

The package has seven layers. An arrow means "may import". A module
may also import modules in its own layer.

```mermaid
---
config:
  theme: base
  themeVariables:
    fontFamily: "system-ui, -apple-system, Segoe UI, Helvetica, sans-serif"
    primaryColor: "#112d4a"
    primaryTextColor: "#ffffff"
    primaryBorderColor: "#8fd3ff"
    lineColor: "#5b8fb9"
    clusterBkg: "#0a2540"
    clusterBorder: "#6fa6cc"
    titleColor: "#8fd3ff"
    actorBkg: "#183c60"
    actorBorder: "#8fd3ff"
    actorTextColor: "#ffffff"
    actorLineColor: "#5b8fb9"
    signalColor: "#5b8fb9"
    signalTextColor: "#4a90c8"
    labelBoxBkgColor: "#5b8fb9"
    labelBoxBorderColor: "#5b8fb9"
    labelTextColor: "#ffffff"
    loopTextColor: "#4a90c8"
    noteBkgColor: "#5b8fb9"
    noteBorderColor: "#5b8fb9"
    noteTextColor: "#ffffff"
  sequence:
    actorMargin: 90
    mirrorActors: false
---
flowchart TB
    entry["<b>Entry points</b><br/>__main__ main serve serve_server
<i>click, textual-serve</i>"]

    subgraph front ["Front ends: peers, never import each other"]
        direction LR
        cli["<b>CLI output</b><br/>show show_detail show_news
serialize doctor ibkr_importer
<i>plain text and JSON</i>"]
        dash["<b>Dashboard</b><br/>app actions app_actions widgets
forms portfolio_table detail chart
bond_detail history_screen
backtest_detail logviewer tui_helpers
<i>Textual, textual-plotext</i>"]
        cli x-.-x dash
    end

    pipe["<b>Pipelines</b><br/>market history backtest
portfolio_view portfolio_ops workspace
<i>no UI: Textual stops above this line</i>"]
    source["<b>Data sources</b><br/>quote_sources fetcher stock_detail
news_fetcher crypto_fetcher bond_fetcher
candles yahoo yf_session forex
<i>yfinance (yahoo only), httpx, curl_cffi</i>"]
    model["<b>Model and storage</b><br/>models quote bonds dto storage
holdings asset_types detail_rows
<i>PyYAML</i>"]
    infra["<b>Infrastructure</b><br/>exchanges market_session
formatting stats log
<i>exchange_calendars</i>"]

    entry --> front
    front --> pipe
    pipe --> source
    source --> model
    model --> infra

    classDef hi fill:#183c60,stroke:#8fd3ff,stroke-width:2px
    classDef pink fill:#2b2547,stroke:#ff5c8a,stroke-width:2px
    classDef ext fill:#0a2540,stroke:#6fa6cc,stroke-dasharray:5 4
    class entry,dash pink
```

The rules:

1. **Imports point down.** A module imports its own layer or a lower
   one. A layer may skip the layers between: the dashboard imports
   `models` directly, for example. Imports inside functions count too.
2. **The front ends are peers.** CLI output and the dashboard both sit
   above the pipelines, but neither imports the other. Code both need
   goes down into a pipeline, such as `portfolio_view` or
   `portfolio_ops`.
3. **Textual stops at the front ends.** Only the entry points and the
   dashboard (outlined in pink) import `textual`, `textual_plotext` or
   `textual_serve`. Everything from the pipelines down can be used from
   a script or a test without starting an app.
4. **yfinance stays in `yahoo`.** No other module imports `yfinance`.
   `yahoo` shares one HTTP session (`yf_session`), and scales and
   checks every price it hands out.

What each layer is for:

| Layer | Answers | Must not |
| --- | --- | --- |
| Entry points | Which command or server runs. | Hold logic a test would need. |
| CLI output | How a result looks as text or JSON. | Import the dashboard or Textual. |
| Dashboard | How a result looks and reacts on screen. | Fetch or compute what the CLI also shows. |
| Pipelines | Which data a view needs, put together once. | Import a UI library or a front end. |
| Data sources | How to get one kind of data from one service. | Know about views or portfolios on screen. |
| Model and storage | What a portfolio is and how it is saved. | Fetch from the network. |
| Infrastructure | Exchanges, sessions, number formats, logging. | Import anything above it. |

## Block diagram

The blocks below are the runtime parts of stonks and the services they
call. Both front ends call the same pipelines, so a number looks the
same in `stonks show`, in `--json` and in the dashboard.

```mermaid
---
config:
  theme: base
  themeVariables:
    fontFamily: "system-ui, -apple-system, Segoe UI, Helvetica, sans-serif"
    primaryColor: "#112d4a"
    primaryTextColor: "#ffffff"
    primaryBorderColor: "#8fd3ff"
    lineColor: "#5b8fb9"
    clusterBkg: "#0a2540"
    clusterBorder: "#6fa6cc"
    titleColor: "#8fd3ff"
    actorBkg: "#183c60"
    actorBorder: "#8fd3ff"
    actorTextColor: "#ffffff"
    actorLineColor: "#5b8fb9"
    signalColor: "#5b8fb9"
    signalTextColor: "#4a90c8"
    labelBoxBkgColor: "#5b8fb9"
    labelBoxBorderColor: "#5b8fb9"
    labelTextColor: "#ffffff"
    loopTextColor: "#4a90c8"
    noteBkgColor: "#5b8fb9"
    noteBorderColor: "#5b8fb9"
    noteTextColor: "#ffffff"
  sequence:
    actorMargin: 90
    mirrorActors: false
---
flowchart TB
    term["<b>Terminal</b><br/>stonks show, add, detail,
feed, doctor, import"]
    tui["<b>Dashboard</b><br/>stonks dashboard: tables,
charts, forms, news"]
    web["<b>Browser</b><br/>stonks serve: one dashboard
per browser tab"]
    web --> tui

    subgraph pipes ["Pipelines: both front ends call the same ones"]
        edits["<b>Portfolio edits</b><br/>portfolio_ops, Workspace"]
        snap["<b>Market snapshot</b><br/>classify holdings, price
them, fetch FX rates"]
        view["<b>Portfolio view</b><br/>rows and totals, once,
for every view"]
        hist["<b>History, backtest</b><br/>daily closes, FX series"]
        more["<b>Detail, news, candles</b><br/>StockDetailFetcher,
NewsFetcher, candles"]
    end
    term --> pipes
    tui --> pipes
    snap --> view

    store["<b>Portfolio store</b><br/>storage.PortfolioStore:
load, save, atomic write"]
    chain["<b>Quote-source chain</b><br/>quote_sources.fetch_quotes:
one chain per asset class"]
    yahoo["<b>yahoo adapter</b><br/>the only yfinance user;
prices in the major unit"]
    gecko["<b>CoinGecko client</b><br/>crypto_fetcher, httpx"]
    bond["<b>Bond pricing</b><br/>bond_fetcher, bonds"]
    edits --> store
    snap --> chain
    chain --> yahoo
    chain --> gecko
    chain --> bond
    hist --> yahoo
    more --> yahoo

    files[("portfolio.yaml<br/>files")]
    yf(["Yahoo Finance<br/>HTTPS, curl_cffi"])
    cg(["CoinGecko API"])
    ust(["US Treasury: FedInvest,<br/>yield curve"])
    store --> files
    yahoo --> yf
    gecko --> cg
    bond --> ust

    classDef hi fill:#183c60,stroke:#8fd3ff,stroke-width:2px
    classDef pink fill:#2b2547,stroke:#ff5c8a,stroke-width:2px
    classDef ext fill:#0a2540,stroke:#6fa6cc,stroke-dasharray:5 4
    class tui,chain hi
    class yahoo pink
    class files,yf,cg,ust ext
```

| Block | Modules | Does |
| --- | --- | --- |
| Terminal | `main`, `show`, `show_detail`, `show_news`, `serialize`, `doctor`, `ibkr_importer` | Parses the command, calls a pipeline, prints text or JSON. |
| Dashboard | `app`, `actions`, `widgets`, `forms` and the screens | Shows portfolios, refreshes them on a timer, edits them through forms. |
| Browser | `serve`, `serve_server` | Runs one dashboard process per browser tab and checks `Host` and `Origin`. |
| Portfolio edits | `portfolio_ops`, `workspace`, `app_actions` | Adds and changes holdings with the same checks from both front ends; saves, refuses in read-only mode, reloads on a conflict. |
| Market snapshot | `market`, `holdings` | Sorts symbols into stocks, crypto and bonds, prices each class through its chain, and fetches the exchange rates. |
| Portfolio view | `portfolio_view` | Turns portfolios and a snapshot into rows and totals as plain data. |
| History, backtest | `history`, `backtest`, `forex` | Builds value-over-time series and runs backtests. |
| Detail, news, candles | `stock_detail`, `news_fetcher`, `candles`, `detail_rows` | Fetches company data, headlines and chart bars as plain data. |
| Portfolio store | `storage` | Reads and writes one YAML file per portfolio, with a conflict check. |
| Quote-source chain | `quote_sources` | Tries each source in order for the symbols still without a price. |
| yahoo adapter | `yahoo`, `yf_session`, `fetcher` | Owns every yfinance call, the shared session and the minor-unit scaling. |

## Modules by layer

### Entry points

| Module | Role |
| --- | --- |
| `__main__` | `python -m stonks_cli`, which `stonks serve` uses to start dashboards. |
| `main` | The click command line: every `stonks` command and its options. |
| `serve` | `stonks serve`: builds the child command, checks hosts and origins. |
| `serve_server` | textual-serve's server, with the `Host` and `Origin` checks it lacks. |

### CLI output

| Module | Role |
| --- | --- |
| `show` | The `stonks show` table, as text. |
| `show_detail` | The `stonks detail` output. |
| `show_news` | The `stonks feed` output. |
| `serialize` | Plain-data views of portfolios, detail and news for `--json`. |
| `doctor` | `stonks doctor`: checks files, symbols, services and the environment. |
| `ibkr_importer` | Reads an Interactive Brokers Flex Query CSV into positions. |

### Dashboard

| Module | Role |
| --- | --- |
| `app` | `PortfolioApp`: layout, timers, and the price and news workers. |
| `actions` | `PortfolioActionsMixin`: the key-bound flows (add, edit, remove, open a view). |
| `app_actions` | Applies a finished form to a portfolio. |
| `widgets` | The portfolio table, the news feed and the footer with totals. |
| `forms` | Modal forms for holdings, cash, the watchlist and backtests. |
| `portfolio_table` | Colours and sort keys over the rows from `portfolio_view`. |
| `detail` | The stock detail screen. |
| `chart` | The candlestick chart screen: navigation, zoom and drawing. |
| `bond_detail` | The bond detail screen. |
| `history_screen` | The portfolio history screen. |
| `backtest_detail` | The backtest results screen. |
| `logviewer` | Shows the log file inside the app. |
| `tui_helpers` | Textual building blocks the screens share, such as `ThreadGuardMixin`. |

### Pipelines

| Module | Role |
| --- | --- |
| `market` | `build_market_snapshot`: every quote and rate a portfolio view needs. |
| `portfolio_view` | `portfolio_view()`: rows, columns and totals as plain data. |
| `portfolio_ops` | `add_position`, `add_watch`: the checked edits both front ends use. |
| `workspace` | `Workspace`: the portfolios a dashboard session edits, and saving them. |
| `history` | `fetch_portfolio_history`: the value of current holdings over time. |
| `backtest` | `run_backtest`: simulates the current allocation against a benchmark. |

### Data sources

| Module | Role |
| --- | --- |
| `quote_sources` | The `QuoteSource` protocol, its three sources and `fetch_quotes`. |
| `fetcher` | `PriceFetcher`: Yahoo prices, market sessions and exchange rates. |
| `crypto_fetcher` | `CryptoFetcher`: CoinGecko prices through one shared client. |
| `bond_fetcher` | `BondPriceFetcher`: FedInvest prices and the yield-curve model. |
| `stock_detail` | `StockDetailFetcher`: company data and price history. |
| `news_fetcher` | `NewsFetcher`: headlines for the held symbols. |
| `candles` | `CandleData` and the windows the chart fetches and merges. |
| `forex` | Exchange-rate pairs: direct, or crossed through USD. |
| `yahoo` | The only module that imports yfinance. |
| `yf_session` | The HTTP session every yfinance call shares. |

### Model and storage

| Module | Role |
| --- | --- |
| `models` | Positions, cash, watchlist, `Portfolio`, totals and `to_base`. |
| `quote` | `Quote`, price checks and the daily-change maths. |
| `bonds` | Bond terms and pricing maths. |
| `holdings` | `asset_class` and `classify`: which source prices a symbol. |
| `asset_types` | The asset types a portfolio file may name. |
| `dto` | Plain results the forms hand to the edits. |
| `storage` | `PortfolioStore`: YAML in and out, atomic writes, conflict check. |
| `detail_rows` | Which Yahoo fields the detail tables show, and their format. |

### Infrastructure

| Module | Role |
| --- | --- |
| `exchanges` | Exchange metadata, trading sessions and calendars. |
| `market_session` | The session names: pre, regular, post, closed, stale. |
| `formatting` | Plain-text numbers, prices, changes and news times. |
| `stats` | Drawdown and downsampling of price series. |
| `log` | Logging setup. |

## Main flows

### Pricing a portfolio

`market.build_market_snapshot` serves both `stonks show` and the
dashboard. It sorts the symbols by asset class and gives each class its
own chain of sources. `fetch_quotes` tries the sources in order and asks
each one only for the symbols still without a usable price.

```mermaid
---
config:
  theme: base
  themeVariables:
    fontFamily: "system-ui, -apple-system, Segoe UI, Helvetica, sans-serif"
    primaryColor: "#112d4a"
    primaryTextColor: "#ffffff"
    primaryBorderColor: "#8fd3ff"
    lineColor: "#5b8fb9"
    clusterBkg: "#0a2540"
    clusterBorder: "#6fa6cc"
    titleColor: "#8fd3ff"
    actorBkg: "#183c60"
    actorBorder: "#8fd3ff"
    actorTextColor: "#ffffff"
    actorLineColor: "#5b8fb9"
    signalColor: "#5b8fb9"
    signalTextColor: "#4a90c8"
    labelBoxBkgColor: "#5b8fb9"
    labelBoxBorderColor: "#5b8fb9"
    labelTextColor: "#ffffff"
    loopTextColor: "#4a90c8"
    noteBkgColor: "#5b8fb9"
    noteBorderColor: "#5b8fb9"
    noteTextColor: "#ffffff"
  sequence:
    actorMargin: 90
    mirrorActors: false
---
flowchart LR
    p["<b>portfolios</b><br/>from the YAML files"]
    c["<b>holdings.classify</b><br/>one asset class
per symbol"]
    s1["<b>stocks: YahooQuotes</b><br/>extended hours, then batch,
then one symbol at a time"]
    k1["<b>crypto: CoinGeckoQuotes</b><br/>coin IDs from the files,
one shared client"]
    k2["<b>YahooQuotes</b><br/>regular hours, for
what CoinGecko missed"]
    b1["<b>bonds: BondQuotes</b><br/>manual price, FedInvest,
or the yield-curve model"]
    q["<b>fetch_quotes</b><br/>first usable price wins;
each price checked once"]
    fx["<b>PriceFetcher</b><br/>fetch_forex_rates: direct
pair, or crossed through USD"]
    snap["<b>MarketSnapshot</b><br/>quotes and rates"]
    p --> c
    c --> s1
    c --> k1
    k1 --> k2
    c --> b1
    s1 --> q
    k1 --> q
    k2 --> q
    b1 --> q
    q --> snap
    p --> fx
    fx --> snap

    classDef hi fill:#183c60,stroke:#8fd3ff,stroke-width:2px
    classDef pink fill:#2b2547,stroke:#ff5c8a,stroke-width:2px
    classDef ext fill:#0a2540,stroke:#6fa6cc,stroke-dasharray:5 4
    class q,snap hi
    class s1,k2,fx pink
```

A symbol keeps the first quote with a usable price. If no source prices
it, it keeps the first partial quote, such as an exchange code without
a price, or no quote at all.

### `stonks show` and `--json`

```mermaid
---
config:
  theme: base
  themeVariables:
    fontFamily: "system-ui, -apple-system, Segoe UI, Helvetica, sans-serif"
    primaryColor: "#112d4a"
    primaryTextColor: "#ffffff"
    primaryBorderColor: "#8fd3ff"
    lineColor: "#5b8fb9"
    clusterBkg: "#0a2540"
    clusterBorder: "#6fa6cc"
    titleColor: "#8fd3ff"
    actorBkg: "#183c60"
    actorBorder: "#8fd3ff"
    actorTextColor: "#ffffff"
    actorLineColor: "#5b8fb9"
    signalColor: "#5b8fb9"
    signalTextColor: "#4a90c8"
    labelBoxBkgColor: "#5b8fb9"
    labelBoxBorderColor: "#5b8fb9"
    labelTextColor: "#ffffff"
    loopTextColor: "#4a90c8"
    noteBkgColor: "#5b8fb9"
    noteBorderColor: "#5b8fb9"
    noteTextColor: "#ffffff"
  sequence:
    actorMargin: 90
    mirrorActors: false
---
flowchart LR
    main["<b>main</b><br/>stonks show
or show --json"]
    load["<b>1. PortfolioStore.load()</b><br/>one Portfolio per file"]
    snap["<b>2. build_market_snapshot</b><br/>one MarketSnapshot
for all portfolios"]
    out["<b>3. format_show_table</b><br/>or serialize.show_data"]
    view["<b>portfolio_view()</b><br/>rows and totals
as plain data"]
    text(["text table or JSON"])
    main --> load
    main --> snap
    main --> out
    out --> view
    out --> text

    classDef hi fill:#183c60,stroke:#8fd3ff,stroke-width:2px
    classDef pink fill:#2b2547,stroke:#ff5c8a,stroke-width:2px
    classDef ext fill:#0a2540,stroke:#6fa6cc,stroke-dasharray:5 4
    class main,view hi
```

The dashboard builds its table from the same `portfolio_view` result.
`portfolio_table` only adds colours and sort keys.

### A dashboard price refresh

```mermaid
---
config:
  theme: base
  themeVariables:
    fontFamily: "system-ui, -apple-system, Segoe UI, Helvetica, sans-serif"
    primaryColor: "#112d4a"
    primaryTextColor: "#ffffff"
    primaryBorderColor: "#8fd3ff"
    lineColor: "#5b8fb9"
    clusterBkg: "#0a2540"
    clusterBorder: "#6fa6cc"
    titleColor: "#8fd3ff"
    actorBkg: "#183c60"
    actorBorder: "#8fd3ff"
    actorTextColor: "#ffffff"
    actorLineColor: "#5b8fb9"
    signalColor: "#5b8fb9"
    signalTextColor: "#4a90c8"
    labelBoxBkgColor: "#5b8fb9"
    labelBoxBorderColor: "#5b8fb9"
    labelTextColor: "#ffffff"
    loopTextColor: "#4a90c8"
    noteBkgColor: "#5b8fb9"
    noteBorderColor: "#5b8fb9"
    noteTextColor: "#ffffff"
  sequence:
    actorMargin: 90
    mirrorActors: false
---
sequenceDiagram
    participant T as timer<br/>UI thread
    participant A as PortfolioApp<br/>UI thread
    participant W as price worker<br/>worker thread
    participant K as market<br/>build_market_snapshot
    T->>A: _refresh_prices()
    Note over A,K: if a refresh is already running
    Note right of A: marks the refresh stale
    Note over A,K: otherwise
    A->>W: _price_worker(deepcopy(portfolios))
    W->>K: build_market_snapshot(copy)
    K-->>W: MarketSnapshot
    W->>A: call_from_thread(_prices_fetched)
    Note right of A: applies the snapshot, redraws
    Note over A,K: if it was marked stale meanwhile
    Note right of A: calls _refresh_prices() again
```

A holding added during a refresh is priced right after it: the edit
marks the refresh stale, and the next run sees the new holding.

### Saving an edit

```mermaid
---
config:
  theme: base
  themeVariables:
    fontFamily: "system-ui, -apple-system, Segoe UI, Helvetica, sans-serif"
    primaryColor: "#112d4a"
    primaryTextColor: "#ffffff"
    primaryBorderColor: "#8fd3ff"
    lineColor: "#5b8fb9"
    clusterBkg: "#0a2540"
    clusterBorder: "#6fa6cc"
    titleColor: "#8fd3ff"
    actorBkg: "#183c60"
    actorBorder: "#8fd3ff"
    actorTextColor: "#ffffff"
    actorLineColor: "#5b8fb9"
    signalColor: "#5b8fb9"
    signalTextColor: "#4a90c8"
    labelBoxBkgColor: "#5b8fb9"
    labelBoxBorderColor: "#5b8fb9"
    labelTextColor: "#ffffff"
    loopTextColor: "#4a90c8"
    noteBkgColor: "#5b8fb9"
    noteBorderColor: "#5b8fb9"
    noteTextColor: "#ffffff"
  sequence:
    actorMargin: 90
    mirrorActors: false
---
sequenceDiagram
    participant U as dashboard<br/>UI thread
    participant A as app_actions<br/>form result
    participant O as portfolio_ops<br/>shared with the CLI
    participant W as Workspace<br/>session
    participant S as PortfolioStore<br/>storage
    U->>A: add_equity(result, portfolio)
    A->>O: add_position(portfolio, ...)
    O-->>A: holding added and checked
    A-->>U: None, or an error
    U->>W: save(index)
    Note over U,S: if the dashboard is read-only
    W-->>U: READ_ONLY_MSG
    Note over U,S: if the file is unchanged on disk
    W->>S: save(portfolio)
    S-->>W: written atomically
    W-->>U: None
    Note over U,S: if the file changed outside the app
    W->>S: save(portfolio)
    S-->>W: PortfolioConflictError
    W->>S: load()
    W-->>U: reloaded: repeat the edit
```

`stonks add` calls the same `portfolio_ops` functions, so a holding
passes the same checks from either front end; the CLI then saves
through `_load_mutate_save()` in `main` instead of `Workspace`. After a
successful save the dashboard asks for a price refresh, which prices
the new holding.

## Data rules

- **Quotes are checked once.** `quote_sources._checked` clears any
  price or previous close that is not a finite positive number before
  a quote reaches a view.
- **Prices reach the views in the major unit.** Yahoo quotes some
  exchanges in pence, cents or agorot. `yahoo.TickerData` (candles,
  quote details, analyst targets) scales its prices itself, from the
  currency Yahoo sends with them. The batched helpers
  `yahoo.download_close` and `yahoo.last_price` return Yahoo's own
  unit. The prices they give the views pass through
  `quote_sources.YahooQuotes` or `history`, which look up each
  symbol's currency and divide with `exchanges.quote_price_divisor`
  (`doctor` only checks that a price exists). A new caller that shows
  their prices does the same.
- **One way to an exchange rate.** `forex` picks the direct pair or the
  cross through USD, for the snapshot and for history alike.
- **One conversion into the base currency.** `models.to_base` converts
  every value. A missing rate gives `None`, not an unconverted number.
- **One set of field checks per model.** `models` checks a field the
  same way whether it comes from a YAML file, a form or `stonks add`.
- **Totals come from one computation.** `portfolio_totals` gives value,
  change and P&L together. A total that cannot be computed, including
  an infinite one, is `None`.
- **Fetchers return data, views format it.** `stock_detail` and
  `news_fetcher` return numbers and timestamps; `detail_rows` and
  `formatting` turn them into text.

## Threads in the dashboard

Network calls run in Textual worker threads so the screen never waits.
Three rules keep the threads apart:

1. **Workers get copies or arguments.** The UI thread reads what a
   worker needs and passes it in: the price refresh gets a deep copy of
   the portfolios, the news refresh the list of symbols, a chart fetch
   the zoom level its window belongs to. The history and backtest
   screens do not follow this yet: their workers read the portfolio the
   screen was opened with, which is the dashboard's own object. New
   workers take their inputs as arguments.
2. **Results come back through `call_from_thread`.** `ThreadGuardMixin`
   wraps it, so a worker that finishes during shutdown is ignored.
3. **Late results are dropped.** A chart window fetched for a zoom
   level the user has left is thrown away. A price refresh asked for
   during another one runs after it, not alongside it.

## How the rules are enforced

| Rule | Checked by |
| --- | --- |
| Imports point down, front ends are peers, Textual stays in the UI | `tests/test_layers.py`, which fails naming the module and line |
| Every module has a layer | `tests/test_layers.py` |
| Imports are absolute, so the layer test sees them all | ruff rule `TID252` in `pyproject.toml` |
| yfinance only in `yahoo` | ruff rule `TID251` in `pyproject.toml` |
| Tests do not reach the network | pytest-socket in `pyproject.toml`, curl_cffi blocked in `tests/conftest.py` |
| Types | mypy |
| Source and docs are ASCII | `scripts/check_unicode_symbols.sh` |

`make check-all` runs all of them, and CI runs `make check-all` on
every pull request.

`tests/test_layers.py` reads the modules directly under
`src/stonks_cli` and the `LAYERS` table at its top. It does not read
this page: the layer diagram and the module tables are kept up to date
by hand.

## Where new code goes

- **A new module:** pick its layer by what it imports and who uses it,
  and add it to `LAYERS` in `tests/test_layers.py`. The test fails
  until you do.
- **Then this page:** add the module to the layer diagram and to its
  layer's table above. No test checks them.
- **A new price source:** write a class with `name` and
  `fetch_quotes(symbols)` in `quote_sources`, and add it to the chain
  for its asset class in `market`.
- **A new Yahoo call:** add a function to `yahoo` that returns plain
  data in the major unit. Call that function from the data source.
- **A new number on screen:** compute it in a pipeline or the model,
  format it in `formatting` or `detail_rows`, and show it from both
  front ends if both need it.
- **A new dashboard screen:** put it in the dashboard layer. Its
  workers take their inputs as arguments, and it fetches through a
  data source, never through `yahoo` directly.
- **A new edit:** add it to `portfolio_ops` so the CLI and the
  dashboard share it. Each front end then saves its own way. The
  dashboard saves through `Workspace`, which reloads and asks again
  when the file changed outside the app. A CLI command saves through
  `_load_mutate_save()` in `main`, which loads the `PortfolioStore`,
  applies the edit and saves it, and reports a conflict as an error.
