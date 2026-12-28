# Serving the dashboard in a browser

`stonks serve` puts the dashboard in a web browser. It is the same
dashboard as in the terminal, relayed by
[textual-serve](https://github.com/Textualize/textual-serve), so it looks and
works the same.

This is an experiment: it decides whether a separate web interface is worth
building.

## Install

`serve` needs the `serve` extra:

```bash
pipx install 'stonks-cli[serve]'
# or
pip install 'stonks-cli[serve]'
```

## Run

```bash
stonks serve                  # http://127.0.0.1:8000
stonks -p work serve          # serve another portfolio
stonks serve --port 9000      # another port
stonks serve --refresh 30     # refresh prices every 30 seconds
```

Open the printed address in a browser.

| Option          | Default     | Meaning                                                   |
| --------------- | ----------- | --------------------------------------------------------- |
| `--host`        | `127.0.0.1` | Address to listen on                                      |
| `--port`        | `8000`      | Port to listen on                                         |
| `--public-url`  | from host   | Address the browser uses, when it differs (reverse proxy) |
| `--refresh`     | `60`        | Price refresh interval in seconds                         |
| `--allow-edits` | off         | Let browser users add, edit and remove holdings           |

## Security

`serve` has no authentication of its own. It keeps you safe by default:

- **Read-only.** Browser users can look at the portfolio but not change it:
  the dashboard runs with `--read-only` unless you pass `--allow-edits`.
- **This machine only.** It listens on `127.0.0.1`, so nothing else on the
  network can reach it. Any other `--host` prints a warning.
- **Its own page only.** Requests must name the server in their `Host`
  header and the WebSocket must come from the dashboard page, so another
  website open in your browser cannot read the dashboard.

To reach it from another machine, put a reverse proxy in front that adds a
password and TLS, and keep `serve` on `127.0.0.1`. With
[Caddy](https://caddyserver.com/), which also gets the certificate:

```text
stonks.example.com {
    basic_auth {
        # caddy hash-password --plaintext 'your password'
        alice $2a$14$...
    }
    reverse_proxy 127.0.0.1:8000
}
```

```bash
stonks serve --public-url https://stonks.example.com
```

`--public-url` tells the page where to open its WebSocket; without it, the
browser would try `127.0.0.1`. nginx works too, as long as it forwards the
WebSocket upgrade headers on `/ws`.

## From a phone on your network

For a quick look from another device on a trusted home network, listen on
every address and tell `serve` the address the phone uses:

```bash
stonks serve --host 0.0.0.0 --public-url http://192.168.1.20:8000
```

Use your computer's own address in place of `192.168.1.20`. `--public-url`
is required with `0.0.0.0`: without it the page would send the browser to
`0.0.0.0`, and it would show an empty dashboard. Anyone on the network can
open it, so keep it read-only.

## How it works

Each browser tab starts its own dashboard process on the server, and each
one fetches prices on its own. That is fine for a few viewers; many tabs
mean many requests to Yahoo Finance.

Links (news headlines) open in your browser, not on the server.
