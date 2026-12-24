"""
The tiers only import downwards: presentation -> business -> data -> shared.

Every import is read from the source, so one hidden inside a function or a
`TYPE_CHECKING` block counts too. docs/architecture.md explains the rule.
"""

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

# what each tier may import, besides itself and libraries
MAY_IMPORT = {
    "presentation": {"business", "shared"},
    "business": {"data", "shared"},
    "data": {"shared"},
    "shared": set(),
}

# not part of the running app, so nothing in it may lean on them
OUTSIDE = {"evaluation", "main", "scripts", "tests", "voice", "worker"}

# "path/of/file.py": {"imported tier": "why it is allowed"}; none is needed today
EXCEPTIONS: dict[str, dict[str, str]] = {}


def imported_packages(source: str) -> set[str]:
    """
    The top-level packages a file imports, wherever in the file it does so.

    Relative imports are left out: Python does not let one leave its own
    top-level package, so it cannot cross a tier.
    """
    found = set()

    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found |= {alias.name.partition(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and not node.level:
            found.add(node.module.partition(".")[0])
        elif isinstance(node, ast.Call) and node.args and isinstance(node.args[0], ast.Constant):
            # importlib.import_module("data.x") and __import__("data.x")
            called = getattr(node.func, "attr", getattr(node.func, "id", ""))
            if called in ("import_module", "__import__"):
                found.add(str(node.args[0].value).partition(".")[0])

    return found


def files_of(tier: str) -> list[Path]:
    return sorted((ROOT / tier).rglob("*.py"))


@pytest.mark.parametrize("tier", MAY_IMPORT)
def test_a_tier_only_imports_what_is_below_it(tier):
    ours = set(MAY_IMPORT) | OUTSIDE
    broken = []

    for path in files_of(tier):
        name = path.relative_to(ROOT).as_posix()
        imported = imported_packages(path.read_text(encoding="utf-8"))
        allowed = MAY_IMPORT[tier] | {tier} | set(EXCEPTIONS.get(name, {}))
        broken += [f"{name} imports {package}" for package in sorted((imported & ours) - allowed)]

    assert not broken, f"{tier} may import {sorted(MAY_IMPORT[tier])} only:\n" + "\n".join(broken)


@pytest.mark.parametrize("tier", MAY_IMPORT)
def test_every_folder_with_code_is_a_package(tier):
    """Without an __init__.py a folder still imports, and tools quietly skip it. Alembic loads its migrations by path."""
    files = [path for path in files_of(tier) if "migrations" not in path.parts]

    assert files
    assert not [path for path in files if not (path.parent / "__init__.py").is_file()]


def test_every_exception_is_still_needed_and_says_why():
    for name, reasons in EXCEPTIONS.items():
        imported = imported_packages((ROOT / name).read_text(encoding="utf-8"))
        assert all(reason.strip() for reason in reasons.values()), name
        assert set(reasons) <= imported, f"{name} no longer needs its exception"


@pytest.mark.parametrize(
    "source",
    [
        "import data.storage.s3",
        "from data.storage import s3",
        "def f():\n    from data.storage import s3",
        "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    from data import storage",
        "import importlib\nimportlib.import_module('data.storage')",
    ],
)
def test_the_check_sees_every_way_of_importing(source):
    assert "data" in imported_packages(source)
