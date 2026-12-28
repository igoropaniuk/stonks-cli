# Ticker symbols and exchange suffixes

Yahoo Finance uses a dot-suffix convention to identify non-US exchanges.
Append the appropriate suffix to the base ticker symbol.

## Americas

| Suffix   | Exchange                    | Country   |
| -------- | --------------------------- | --------- |
| *(none)* | NYSE / NASDAQ / AMEX        | USA       |
| `.SA`    | B3 (São Paulo)              | Brazil    |
| `.BA`    | Buenos Aires Stock Exchange | Argentina |
| `.MX`    | Bolsa Mexicana de Valores   | Mexico    |
| `.SN`    | Santiago Stock Exchange     | Chile     |
| `.LIM`   | Lima Stock Exchange         | Peru      |

## Canada

| Suffix | Exchange               | Country |
| ------ | ---------------------- | ------- |
| `.TO`  | Toronto Stock Exchange | Canada  |
| `.V`   | TSX Venture Exchange   | Canada  |

## Europe

| Suffix | Exchange                 | Country     |
| ------ | ------------------------ | ----------- |
| `.L`   | London Stock Exchange    | UK          |
| `.PA`  | Euronext Paris           | France      |
| `.AS`  | Euronext Amsterdam       | Netherlands |
| `.BR`  | Euronext Brussels        | Belgium     |
| `.LS`  | Euronext Lisbon          | Portugal    |
| `.MI`  | Borsa Italiana           | Italy       |
| `.DE`  | XETRA                    | Germany     |
| `.F`   | Frankfurt Stock Exchange | Germany     |
| `.SW`  | SIX Swiss Exchange       | Switzerland |
| `.ST`  | Nasdaq Stockholm         | Sweden      |
| `.HE`  | Nasdaq Helsinki          | Finland     |
| `.CO`  | Nasdaq Copenhagen        | Denmark     |
| `.OL`  | Oslo Børs                | Norway      |
| `.WA`  | Warsaw Stock Exchange    | Poland      |
| `.AT`  | Athens Stock Exchange    | Greece      |

> Yahoo quotes London tickers in pence (`GBp`). stonks-cli converts those
> prices to pounds, so enter `avg_cost` in pounds and set `currency: GBP`.
> The same applies to Johannesburg (`ZAc`, cents) and Tel Aviv (`ILA`,
> agorot) quotes.

## Asia-Pacific

| Suffix | Exchange                       | Country     |
| ------ | ------------------------------ | ----------- |
| `.AX`  | Australian Securities Exchange | Australia   |
| `.NZ`  | New Zealand Exchange           | New Zealand |
| `.HK`  | Hong Kong Stock Exchange       | Hong Kong   |
| `.T`   | Tokyo Stock Exchange           | Japan       |
| `.KS`  | Korea Exchange (KOSPI)         | South Korea |
| `.KQ`  | KOSDAQ                         | South Korea |
| `.TW`  | Taiwan Stock Exchange          | Taiwan      |
| `.TWO` | Taiwan OTC                     | Taiwan      |
| `.SS`  | Shanghai Stock Exchange        | China       |
| `.SZ`  | Shenzhen Stock Exchange        | China       |
| `.NS`  | National Stock Exchange        | India       |
| `.BO`  | Bombay Stock Exchange          | India       |
| `.JK`  | Indonesia Stock Exchange       | Indonesia   |
| `.SI`  | Singapore Exchange             | Singapore   |
| `.KL`  | Bursa Malaysia                 | Malaysia    |
| `.BK`  | Stock Exchange of Thailand     | Thailand    |
| `.VN`  | Ho Chi Minh Stock Exchange     | Vietnam     |

## Cryptocurrency

Crypto symbols follow Yahoo Finance's `BASE-QUOTE` convention (e.g. `BTC-USD`).
Prices are fetched from the **CoinGecko public API** instead of Yahoo Finance.
No API key is required; set `COINGECKO_DEMO_API_KEY` in your environment to
use a Demo key for higher rate limits.

Set `asset_type: crypto` and provide an `external_id` (the CoinGecko coin ID)
for each crypto position or watchlist item. The `external_id` disambiguates
symbols that map to multiple coins and avoids a runtime search API call.

| Name      | Yahoo Finance symbol | CoinGecko `external_id` |
| --------- | -------------------- | ----------------------- |
| Bitcoin   | `BTC-USD`            | `bitcoin`               |
| Ethereum  | `ETH-USD`            | `ethereum`              |
| Solana    | `SOL-USD`            | `solana`                |
| Cardano   | `ADA-USD`            | `cardano`               |
| Dogecoin  | `DOGE-USD`           | `dogecoin`              |
| Polygon   | `MATIC-USD`          | `matic-network`         |
| Chainlink | `LINK-USD`           | `chainlink`             |
| Uniswap   | `UNI-USD`            | `uniswap`               |

If `external_id` is omitted, stonks-cli resolves the coin automatically using
a bundled symbol map (11 000+ entries) and falls back to the CoinGecko
`/search` endpoint for ambiguous symbols, ranked by market cap.

## Examples

| Symbol      | Instrument                |
| ----------- | ------------------------- |
| `AAPL`      | Apple (NASDAQ)            |
| `ASML.AS`   | ASML (Euronext Amsterdam) |
| `7203.T`    | Toyota (Tokyo SE)         |
| `HSBA.L`    | HSBC (London SE)          |
| `005930.KS` | Samsung (KOSPI)           |
| `BTC-USD`   | Bitcoin / USD             |
| `ETH-USD`   | Ethereum / USD            |
