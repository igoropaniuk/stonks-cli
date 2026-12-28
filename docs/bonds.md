# Bonds

Add a `bond` block to a position to track an individual bond. `quantity` is
the number of bonds and `avg_cost` is the clean purchase price in percent of
par, as brokers quote it.

```yaml
portfolio:
  positions:
    - symbol: UST5.0SEP31        # any unique label
      quantity: 15               # number of bonds
      avg_cost: 100.47           # clean price, percent of par
      currency: USD
      bond:
        maturity: 2031-09-30
        coupon: 5.0              # annual rate, percent
        cusip: 91282CRN3         # enables automatic Treasury pricing
        # face_value: 1000       # par per bond (default 1000)
        # frequency: 2           # coupons per year: 1, 2, 4 or 12 (default 2)
        # price: 100.47          # manual clean price; overrides fetched prices
```

| Field        | Type   | Required | Description                                              |
| ------------ | ------ | -------- | -------------------------------------------------------- |
| `maturity`   | date   | yes      | Maturity date, `YYYY-MM-DD`                              |
| `coupon`     | float  | yes      | Annual coupon rate in percent (`0` for zero-coupon)      |
| `face_value` | float  | no       | Par amount of one bond; defaults to `1000`               |
| `frequency`  | int    | no       | Coupons per year: `1`, `2`, `4` or `12`; defaults to `2` |
| `cusip`      | string | no       | Nine-character CUSIP                                     |
| `price`      | float  | no       | Manual clean price in percent of par                     |

Each bond is priced from the first source that works. The Exchange column
shows which one was used.

| Source                                                         | Label       | Applies to                              |
| -------------------------------------------------------------- | ----------- | --------------------------------------- |
| Manual `price` from the YAML                                   | `Manual`    | Any bond                                |
| [Treasury FedInvest][fedinvest] end-of-day price for the CUSIP | `UST`       | U.S. Treasuries (CUSIP starting `912`)  |
| Model price from the [Treasury par yield curve][par-curve]     | `UST model` | U.S. Treasuries not listed by FedInvest |

Both Treasury sources publish once a day, so prices are fetched at most once
an hour. FedInvest posts the current day's prices after about 1 p.m. Eastern;
until then the previous business day's price is shown. Bonds that are not
U.S. Treasuries need a manual `price`.

Market value is the clean value plus accrued interest, which is what the
position would fetch if sold. Unrealized P&L uses the clean price only, so
accrued interest is not counted as a gain. Bonds are left out of backtests,
since there is no price history for individual bonds.

[fedinvest]: https://www.treasurydirect.gov/GA-FI/FedInvest/todaySecurityPriceDate
[par-curve]: https://home.treasury.gov/resource-center/data-chart-center/interest-rates/TextView?type=daily_treasury_yield_curve

> Bond ETFs such as `TLT` are ordinary tickers. Add them without a `bond`
> block; `asset_type: bond` on its own is just a label.
