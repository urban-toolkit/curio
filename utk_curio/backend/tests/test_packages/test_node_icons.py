"""A node's icon is its package's manifest's to name (owner, 2026-12-30): the
backend's code names none, so a new icon is a change of a manifest alone. The
page's code is held to the same (``manifestsNameNodeIcons.test.ts``).
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

_APP = Path(__file__).resolve().parents[2] / "app"
_ICON = re.compile(r"\bfa-(?:solid|brands):[a-z0-9-]+")


def _icons_named(path: Path) -> list[str]:
    """The icons the code of *path* names, its docstrings apart."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    said = {id(one.value) for one in ast.walk(tree) if isinstance(one, ast.Expr)}
    return [
        f"{path.relative_to(_APP)}:{one.lineno} {icon}"
        for one in ast.walk(tree)
        if isinstance(one, ast.Constant) and isinstance(one.value, str) and id(one) not in said
        for icon in _ICON.findall(one.value)
    ]


def test_no_code_of_the_backend_names_a_nodes_icon():
    files = sorted(_APP.rglob("*.py"))
    assert _APP / "packages" / "application" / "function_nodes.py" in files
    assert [icon for path in files for icon in _icons_named(path)] == []
