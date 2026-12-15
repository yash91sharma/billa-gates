"""The mount roots are defined once, in app/core/paths.py.

They were defined in five modules, so a test pointing the app at a temporary
directory had to patch each copy — and one it missed read the real path.
"""

import ast
from pathlib import Path

from app.core import paths

APP = Path(__file__).resolve().parent.parent / "app"
ROOTS = {"/sources", "/destinations"}


def test_the_roots_are_the_container_mount_points():
    assert paths.SOURCES_ROOT == "/sources"
    assert paths.DESTINATIONS_ROOT == "/destinations"


def test_no_other_module_assigns_a_mount_root():
    offenders = []
    for file in APP.rglob("*.py"):
        if file == APP / "core" / "paths.py":
            continue
        for node in ast.walk(ast.parse(file.read_text())):
            value = getattr(node, "value", None)
            if (
                isinstance(node, (ast.Assign, ast.AnnAssign))
                and isinstance(value, ast.Constant)
                and value.value in ROOTS
            ):
                offenders.append(f"{file.relative_to(APP)}:{node.lineno}")
    assert offenders == []
