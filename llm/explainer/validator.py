"""Deterministic Python AST safety validator for generated or user-edited Manim code.

Never replace this guardrail with an LLM call. Generated code must NEVER run
inside FastAPI or the Redis worker; even before sending to an isolated Manim MCP
container (or returning to the user to run locally/Colab), it must pass strict checks.
"""

from __future__ import annotations

import ast
from typing import Any

MAX_CODE_BYTES = 50 * 1024

ALLOWED_IMPORT_ROOTS = frozenset({"manim", "math", "numpy"})

BLOCKED_CALL_NAMES = frozenset({
    "eval",
    "exec",
    "compile",
    "__import__",
    "open",
    "input",
    "breakpoint",
    "globals",
    "locals",
    "vars",
    "dir",
    "getattr",
    "setattr",
    "delattr",
    "type",
    "memoryview",
})

BLOCKED_DUNDER_ATTRS = frozenset({
    "__class__",
    "__bases__",
    "__mro__",
    "__subclasses__",
    "__globals__",
    "__builtins__",
    "__code__",
    "__closure__",
    "__dict__",
    "__import__",
    "__loader__",
    "__spec__",
})


def _is_scene_base(base: ast.expr) -> bool:
    if isinstance(base, ast.Name):
        return base.id in ("Scene", "MovingCameraScene", "ThreeDScene", "ZoomedScene")
    if isinstance(base, ast.Attribute):
        return base.attr in ("Scene", "MovingCameraScene", "ThreeDScene", "ZoomedScene")
    return False


def validate_manim_code(code: str, *, use_latex: bool = False) -> dict[str, Any]:
    """Validate Manim Python source using AST inspection.

    Returns:
        {"valid": bool, "errors": list[str], "warnings": list[str], "scene_classes": list[str]}
    """
    errors: list[str] = []
    warnings: list[str] = []
    scene_classes: list[str] = []

    if not isinstance(code, str) or not code.strip():
        return {"valid": False, "errors": ["Manim script is empty."], "warnings": [], "scene_classes": []}

    encoded = code.encode("utf-8", errors="replace")
    if len(encoded) > MAX_CODE_BYTES:
        return {
            "valid": False,
            "errors": [f"Script exceeds maximum allowed size ({MAX_CODE_BYTES // 1024} KB)."],
            "warnings": [],
            "scene_classes": [],
        }

    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        return {
            "valid": False,
            "errors": [f"Syntax error at line {exc.lineno}: {exc.msg}"],
            "warnings": [],
            "scene_classes": [],
        }

    for node in ast.walk(tree):
        # 1. Strict import allowlist
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                if root not in ALLOWED_IMPORT_ROOTS:
                    errors.append(f"Disallowed import '{alias.name}' at line {node.lineno}.")
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            root = mod.split(".")[0] if mod else ""
            if node.level > 0 or root not in ALLOWED_IMPORT_ROOTS:
                errors.append(f"Disallowed import from '{mod or '.'}' at line {node.lineno}.")

        # 2. Block dangerous calls & LaTeX calls when LaTeX is disabled
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name):
                fn = node.func.id
                if fn in BLOCKED_CALL_NAMES:
                    errors.append(f"Disallowed call '{fn}()' at line {node.lineno}.")
                if not use_latex and fn in ("Tex", "MathTex", "SingleStringMathTex"):
                    warnings.append(
                        f"'{fn}()' at line {node.lineno} requires LaTeX; prefer Text() for TeX-free rendering."
                    )
            elif isinstance(node.func, ast.Attribute):
                if node.func.attr in BLOCKED_CALL_NAMES:
                    errors.append(f"Disallowed method call '.{node.func.attr}()' at line {node.lineno}.")
                if node.func.attr == "ShowCreation":
                    warnings.append(
                        f"ShowCreation at line {node.lineno} is deprecated in Manim CE; use Create()."
                    )

        # 3. Block dunder attribute escapes
        elif isinstance(node, ast.Attribute):
            if node.attr in BLOCKED_DUNDER_ATTRS:
                errors.append(f"Disallowed attribute access '{node.attr}' at line {node.lineno}.")

        # 4. Block direct references to dangerous builtins
        elif isinstance(node, ast.Name):
            if node.id in ("__builtins__", "__import__"):
                errors.append(f"Disallowed identifier '{node.id}' at line {node.lineno}.")

        # 5. Collect Scene subclasses with construct(self)
        elif isinstance(node, ast.ClassDef):
            if any(_is_scene_base(b) for b in node.bases):
                has_construct = any(
                    isinstance(item, ast.FunctionDef) and item.name == "construct"
                    for item in node.body
                )
                if has_construct:
                    scene_classes.append(node.name)
                else:
                    errors.append(f"Scene class '{node.name}' is missing a construct(self) method.")

    if not scene_classes:
        errors.append("No Manim Scene subclass with a construct(self) method was found.")

    return {
        "valid": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "scene_classes": scene_classes,
    }
