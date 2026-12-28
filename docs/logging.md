# Logging

stonks-cli writes structured log messages to a platform-specific directory,
one file per process (`stonks.<pid>.log`); files older than 30 days are
removed at startup:

| Platform | Directory                     |
| -------- | ----------------------------- |
| Linux    | `~/.local/state/stonks/log/`  |
| macOS    | `~/Library/Logs/stonks/`      |
| Windows  | `%LOCALAPPDATA%\stonks\Logs\` |

The default verbosity is `WARNING` (only warnings and errors are recorded).
Use `--log-level` to capture more detail:

```bash
# Capture all debug output
stonks --log-level DEBUG

# Capture info and above
stonks --log-level INFO dashboard --refresh 30
```

Messages from yfinance (such as "possibly delisted" for a symbol Yahoo does
not list) and warnings from the libraries stonks-cli uses are recorded once
per process; later copies of the same message are logged at `DEBUG`, so
they appear only with `--log-level DEBUG`. The last 1024 distinct messages
are remembered, so one that repeats on every refresh stays at `DEBUG`.
Failed news requests are logged as one line; the traceback is added at
`DEBUG`.

Log entries follow the format:

```text
YYYY-MM-DDTHH:MM:SS  LEVEL     logger_name  message
```
