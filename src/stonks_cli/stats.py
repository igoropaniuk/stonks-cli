"""Small statistics over price series."""


def max_drawdown(values: list[float]) -> float:
    """Return maximum drawdown as a negative percentage."""
    if len(values) < 2:
        return 0.0
    peak = values[0]
    max_dd = 0.0
    for v in values[1:]:
        if v > peak:
            peak = v
        dd = (v - peak) / peak * 100 if peak > 0 else 0.0
        if dd < max_dd:
            max_dd = dd
    return max_dd


def downsample(
    values: list[float], dates: list[str], max_points: int = 500
) -> tuple[list[float], list[str]]:
    """Reduce data to at most *max_points* evenly-spaced samples."""
    n = len(values)
    if n <= max_points:
        return values, dates
    step = max(1, n // max_points)
    idx = list(range(0, n, step))
    if idx[-1] != n - 1:
        idx.append(n - 1)
    return [values[i] for i in idx], [dates[i] for i in idx]
