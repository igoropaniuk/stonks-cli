"""The asset types a holding can be tagged with in a portfolio file."""

CRYPTO = "crypto"
ETF = "etf"
BOND = "bond"
COMMODITY = "commodity"
FOREX = "forex"

#: (label, value) pairs for pickers; None is a plain equity.
CHOICES: list[tuple[str, str | None]] = [
    ("Equity (default)", None),
    ("Crypto", CRYPTO),
    ("ETF", ETF),
    ("Bond", BOND),
    ("Commodity", COMMODITY),
    ("Forex", FOREX),
]


def normalize(asset_type: str | None) -> str | None:
    """Return *asset_type* lowercased, or None when it is blank."""
    if asset_type is None:
        return None
    return asset_type.strip().lower() or None
