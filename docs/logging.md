# Logging

stonks-cli writes structured log messages to a platform-specific file:

| Platform | Path                                    |
| -------- | --------------------------------------- |
| Linux    | `~/.local/state/stonks/log/stonks.log`  |
| macOS    | `~/Library/Logs/stonks/stonks.log`      |
| Windows  | `%LOCALAPPDATA%\stonks\Logs\stonks.log` |

The default verbosity is `WARNING` (only warnings and errors are recorded).
Use `--log-level` to capture more detail:

```bash
# Capture all debug output
stonks --log-level DEBUG

# Capture info and above
stonks --log-level INFO dashboard --refresh 30
```

Log entries follow the format:

```text
YYYY-MM-DDTHH:MM:SS  LEVEL     logger_name  message
```
