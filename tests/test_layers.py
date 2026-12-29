"""Keep the package layered: a module imports only its own layer or lower ones.

Every module in ``src/stonks_cli`` belongs to exactly one layer below; a new
module must be added to one.  Imports inside functions count too: a lazy
import is still a dependency.
"""

import ast
from pathlib import Path

import pytest

_PACKAGE = Path(__file__).resolve().parent.parent / "src" / "stonks_cli"

# Top to bottom.
LAYERS: tuple[tuple[str, frozenset[str]], ...] = tuple(
    (name, frozenset(modules.split()))
    for name, modules in (
        ("entry", "__main__ main serve serve_server"),
        ("cli", "show show_detail show_news serialize doctor ibkr_importer"),
        (
            "dashboard",
            "app actions app_actions widgets forms portfolio_table detail chart"
            " bond_detail history_screen backtest_detail logviewer tui_helpers",
        ),
        ("pipeline", "market history backtest portfolio_view portfolio_ops workspace"),
        (
            "source",
            "quote_sources fetcher stock_detail news_fetcher crypto_fetcher"
            " bond_fetcher candles yahoo yf_session forex",
        ),
        ("model", "models quote bonds dto storage holdings asset_types detail_rows"),
        ("infra", "exchanges market_session formatting stats log"),
    )
)

# The two front ends are peers: neither imports the other, though both sit
# above the pipelines.
_PEERS = ("cli", "dashboard")

# Only these layers may use Textual; everything below runs without a UI.
_TEXTUAL_LAYERS = {"entry", "dashboard"}
_TEXTUAL_PACKAGES = {"textual", "textual_plotext", "textual_serve"}

_LAYER_OF = {m: i for i, (_, modules) in enumerate(LAYERS) for m in modules}


def _modules() -> list[str]:
    return sorted(p.stem for p in _PACKAGE.glob("*.py") if p.stem != "__init__")


def _imports(module: str) -> list[tuple[str, int]]:
    """Return ``(imported top-level name, line)`` for every import in *module*.

    Names of this package are returned without the ``stonks_cli.`` prefix.
    """
    tree = ast.parse((_PACKAGE / f"{module}.py").read_text())
    found: list[tuple[str, int]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            if node.module == "stonks_cli":
                names = [f"stonks_cli.{a.name}" for a in node.names]
            else:
                names = [node.module]
        else:
            continue
        for name in names:
            parts = name.split(".")
            own = parts[0] == "stonks_cli" and len(parts) > 1
            found.append((parts[1] if own else parts[0], node.lineno))
    return found


def test_every_module_has_a_layer():
    assert [m for m in _modules() if m not in _LAYER_OF] == []
    assert sorted(_LAYER_OF) == _modules(), "a listed module no longer exists"


@pytest.mark.parametrize("module", _modules())
def test_imports_point_down(module):
    here = _LAYER_OF[module]
    upward = [
        f"{module}:{line} imports {name} ({LAYERS[_LAYER_OF[name]][0]})"
        for name, line in _imports(module)
        if name in _LAYER_OF and _LAYER_OF[name] < here
    ]
    assert upward == [], f"{module} is in the {LAYERS[here][0]} layer"


@pytest.mark.parametrize("module", _modules())
def test_front_ends_do_not_import_each_other(module):
    mine = LAYERS[_LAYER_OF[module]][0]
    if mine not in _PEERS:
        return
    across = [
        f"{module}:{line} imports {name}"
        for name, line in _imports(module)
        if name in _LAYER_OF and LAYERS[_LAYER_OF[name]][0] in set(_PEERS) - {mine}
    ]
    assert across == []


@pytest.mark.parametrize("module", _modules())
def test_textual_stays_in_the_ui(module):
    if LAYERS[_LAYER_OF[module]][0] in _TEXTUAL_LAYERS:
        return
    assert [
        f"{module}:{line} imports {name}"
        for name, line in _imports(module)
        if name in _TEXTUAL_PACKAGES
    ] == []
