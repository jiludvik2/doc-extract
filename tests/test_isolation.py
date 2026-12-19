"""Wave 2 AST and subprocess module-isolation verification tests."""

from __future__ import annotations

import ast
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

_SRC_ROOT = Path(__file__).resolve().parents[1] / "src" / "doc_extract"

_TOP_LEVEL_MODULES = (
    "unwrap",
    "sniff",
    "text",
    "zip",
    "xml",
    "docx",
    "xlsx",
    "pptx",
    "html",
    "pdf",
)

_ALLOWED_SECURITY_IMPORTS: dict[str, frozenset[str]] = {
    "unwrap": frozenset({"error", "fs"}),
    "sniff": frozenset({"error", "fs", "zip"}),
    "text": frozenset({"error", "fs"}),
    "zip": frozenset({"error", "fs", "zip"}),
    "xml": frozenset({"error", "fs", "xml"}),
    "docx": frozenset({"error", "fs", "xml", "zip"}),
    "xlsx": frozenset({"error", "fs", "xml", "zip"}),
    "pptx": frozenset({"error", "fs", "xml", "zip"}),
    "html": frozenset({"error", "fs"}),
    "pdf": frozenset({"error", "fs"}),
}

_FORBIDDEN_MODULE_IMPORTS: dict[str, frozenset[str]] = {
    "text": frozenset({"lxml", "zipfile", "pypdf", "pypdfium2"}),
    "zip": frozenset({"lxml", "pypdf", "pypdfium2"}),
    "xml": frozenset({"zipfile", "pypdf", "pypdfium2"}),
    "html": frozenset({"zipfile", "pypdf", "pypdfium2"}),
    "pdf": frozenset({"lxml", "zipfile"}),
    "docx": frozenset({"pypdf", "pypdfium2"}),
    "xlsx": frozenset({"pypdf", "pypdfium2"}),
    "pptx": frozenset({"pypdf", "pypdfium2"}),
}


def _imported_roots(py_path: Path) -> set[tuple[str, ...]]:
    tree = ast.parse(py_path.read_text(encoding="utf-8"), filename=str(py_path))
    imports: set[tuple[str, ...]] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.add(tuple(alias.name.split(".")))
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, (
                f"{py_path.name} uses relative import level={node.level}"
            )
            if node.module:
                base = tuple(node.module.split("."))
                imports.add(base)
                if base == ("doc_extract", "_security"):
                    for alias in node.names:
                        imports.add(("doc_extract", "_security", alias.name))
    return imports


def test_ast_import_isolation_across_all_modules() -> None:
    forbidden_shared = {"types", "_spans", "upstream_notices"}
    for mod in _TOP_LEVEL_MODULES:
        mod_path = _SRC_ROOT / f"{mod}.py"
        assert mod_path.is_file(), f"Missing module {mod_path}"
        imports = _imported_roots(mod_path)

        # Zero stdlib xml.etree usage anywhere in doc_extract
        for parts in imports:
            assert parts[:2] != ("xml", "etree"), f"{mod}.py imports xml.etree"

        # Zero cross-imports between siblings or deprecated shared modules
        sibling_names = set(_TOP_LEVEL_MODULES) - {mod}
        for parts in imports:
            if parts[0] != "doc_extract" or len(parts) < 2:
                continue
            sub = parts[1]
            assert sub not in forbidden_shared, f"{mod}.py imports doc_extract.{sub}"
            assert sub not in sibling_names, f"{mod}.py cross-imports doc_extract.{sub}"
            if sub == "_security" and len(parts) >= 3:
                sec_mod = parts[2]
                assert sec_mod in _ALLOWED_SECURITY_IMPORTS[mod], (
                    f"{mod}.py imports disallowed _security.{sec_mod}"
                )

        # Forbidden heavy or unrelated third-party/stdlib packages
        for parts in imports:
            assert parts[0] not in _FORBIDDEN_MODULE_IMPORTS.get(mod, frozenset()), (
                f"{mod}.py imports forbidden top-level package {parts[0]}"
            )


def _check_module_import_isolation(
    mod: str,
) -> tuple[str, subprocess.CompletedProcess[str]]:
    others = sorted(set(_TOP_LEVEL_MODULES) - {mod})
    forbidden_pkgs = sorted(_FORBIDDEN_MODULE_IMPORTS.get(mod, frozenset()))
    script = (
        "import importlib, sys\n"
        f"importlib.import_module('doc_extract.{mod}')\n"
        f"loaded = set(sys.modules)\n"
        f"others = {others!r}\n"
        f"leaked_siblings = [m for m in others if f'doc_extract.{{m}}' in loaded]\n"
        f"assert not leaked_siblings, f'sibling leak: {{leaked_siblings}}'\n"
        f"leaked_pkgs = [p for p in {forbidden_pkgs!r} if p in loaded]\n"
        f"assert not leaked_pkgs, f'package leak: {{leaked_pkgs}}'\n"
        "assert 'xml.etree' not in loaded, 'xml.etree loaded'\n"
    )
    proc = subprocess.run(
        [sys.executable, "-c", script],
        check=False,
        capture_output=True,
        text=True,
    )
    return mod, proc


def test_subprocess_runtime_import_isolation() -> None:
    with ThreadPoolExecutor(max_workers=len(_TOP_LEVEL_MODULES)) as pool:
        results = list(pool.map(_check_module_import_isolation, _TOP_LEVEL_MODULES))
    for mod, proc in results:
        assert proc.returncode == 0, f"{mod}: {proc.stderr or proc.stdout}"
