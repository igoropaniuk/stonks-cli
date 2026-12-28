# Portfolio file

stonks-cli stores your portfolio in a YAML file. By default the file is read
from `~/.config/stonks/portfolio.yaml`; you can override this with the
`-p` / `--portfolio` option (see [Commands](commands.md)).

> **Try it first:** run `stonks demo` to explore the dashboard with a sample
> portfolio created in the system temporary directory. Your own portfolio at
> `~/.config/stonks/portfolio.yaml` is never touched.

## File structure

```yaml
portfolio:
  name: Personal          # optional label shown in the dashboard
  base_currency: EUR      # currency of the Total line; defaults to USD
  positions:
    - symbol: AAPL
      quantity: 10
      avg_cost: 150.00
      currency: USD

    - symbol: ASML.AS
      quantity: 5
      avg_cost: 680.00
      currency: EUR

    - symbol: 7203.T
      quantity: 100
      avg_cost: 1850.00
      currency: JPY

    - symbol: BTC-USD
      quantity: 0.5
      avg_cost: 60000.00
      currency: USD
      asset_type: crypto
      external_id: bitcoin

  cash:
    - currency: USD
      amount: 4250.00

    - currency: EUR
      amount: 2100.00

  watchlist:
    - symbol: TSLA
    - symbol: NVDA
    - symbol: LINK-USD
      asset_type: crypto
      external_id: chainlink
```

**Portfolio** fields:

| Field           | Type   | Required | Description                                                     |
| --------------- | ------ | -------- | --------------------------------------------------------------- |
| `name`          | string | no       | Label shown above the table and in multi-portfolio output       |
| `base_currency` | string | no       | ISO 4217 code the Total line is converted to; defaults to `USD` |

Both can also be set with `stonks set name` and `stonks set base-currency`.

**Positions** fields:

| Field         | Type         | Required | Description                                                          |
| ------------- | ------------ | -------- | -------------------------------------------------------------------- |
| `symbol`      | string       | yes      | Yahoo Finance ticker (case-insensitive); use `BASE-USD` for crypto   |
| `quantity`    | int \| float | yes      | Units held; fractional values supported for crypto                   |
| `avg_cost`    | float        | yes      | Average cost per unit (positive)                                     |
| `currency`    | string       | no       | ISO 4217 code; defaults to `USD`                                     |
| `asset_type`  | string       | no       | Asset class: `equity`, `crypto`, `etf`, `bond`, `commodity`, `forex` |
| `external_id` | string       | no       | Provider-specific ID used for price lookup                           |
| `bond`        | mapping      | no       | Bond terms; see [Bonds](bonds.md)                                    |

**Cash** fields:

| Field      | Type   | Required | Description                       |
| ---------- | ------ | -------- | --------------------------------- |
| `currency` | string | yes      | ISO 4217 code (e.g. `USD`, `EUR`) |
| `amount`   | float  | yes      | Cash held (positive)              |

**Watchlist** fields:

| Field         | Type   | Required | Description                                                        |
| ------------- | ------ | -------- | ------------------------------------------------------------------ |
| `symbol`      | string | yes      | Yahoo Finance ticker (case-insensitive); use `BASE-USD` for crypto |
| `asset_type`  | string | no       | Same values as positions; set to `crypto` for CoinGecko routing    |
| `external_id` | string | no       | CoinGecko coin ID (or other provider ID) for unambiguous lookup    |

Watchlist items are displayed in the dashboard with a dimmed style and only
show the live price and daily change -- they have no quantity, cost, or market
value and are **not included** in the portfolio total. Press Enter on a
watchlist row to open the detail screen.

> The file is created and updated automatically when you use the `add`,
> `remove`, `add-cash`, `remove-cash`, `watchlist`, and `set` commands, so
> you only need to create it manually if you prefer to seed your data by hand.

## Ticker symbols

Symbols are Yahoo Finance tickers, such as `AAPL`, `ASML.AS` (Euronext
Amsterdam), `7203.T` (Tokyo) or `BTC-USD`. See
[Ticker symbols](symbols.md) for every exchange suffix and for crypto,
and [Bonds](bonds.md) for individual bonds.
