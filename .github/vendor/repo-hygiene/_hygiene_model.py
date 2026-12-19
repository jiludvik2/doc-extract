"""Shared data model, repository context discovery, and path exclusion helpers."""

from __future__ import annotations

import fnmatch
import os
import re
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Literal

Severity = Literal["error", "warning"]
CheckId = Literal["links", "config", "ci", "agents", "diff"]
CheckStatus = Literal["passed", "failed", "skipped"]
RuleId = Literal[
    "AGENT-R01",
    "DOCS-R02",
    "PY-R04",
    "PY-R05",
    "PY-R06",
    "REACT-R02",
    "SETUP-R02",
    "SETUP-R04",
    "SETUP-R05",
    "VERIFY-A07",
    "VERIFY-R03",
    "VERIFY-R07",
    "VERIFY-R08",
]

DEFAULT_MAX_AGENTS_BYTES = 10240
EXCLUDED_DIR_NAMES: frozenset[str] = frozenset(
    {
        ".git",
        ".venv",
        "venv",
        "node_modules",
        "__pycache__",
        "archive",
        ".audit",
        "evaluations",
    }
)
REQUIRED_RUFF_RULES: tuple[str, ...] = (
    "B",
    "BLE001",
    "C901",
    "E722",
    "PGH003",
    "PGH004",
    "RUF006",
    "RUF100",
    "S110",
    "S112",
)
RETIRED_DELIVERY_PATTERNS: tuple[str, ...] = (
    "check_delivery.py start",
    "delivery-procedures.md",
    "delivery-closeout.md",
)

_FENCE_OPEN_RE = re.compile(r"^[ \t]*(`{3,}|~{3,})(.*)$")
_FENCE_CLOSE_RE = re.compile(r"^[ \t]*(`{3,}|~{3,})[ \t]*$")
_REF_DEF_RE = re.compile(r"^[ ]{0,3}\[([^\]]+)\]:[ \t]+(.+?)[ \t]*$")
_URI_SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
_ATX_HEADING_RE = re.compile(r"^[ ]{0,3}#{1,6}[ \t]+(.+?)(?:[ \t]+#+[ \t]*)?$")
_SETEXT_UNDERLINE_RE = re.compile(r"^[ ]{0,3}(?:={2,}|-{2,})[ \t]*$")
_HTML_ID_RE = re.compile(
    r"""<[A-Za-z][^<>]*?\b(?:id|name)\s*=\s*(?:"([^"]+)"|'([^']+)')""",
    re.IGNORECASE,
)
_MD_LINK_TEXT_RE = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
_MD_REF_LINK_TEXT_RE = re.compile(r"!?\[([^\]]*)\]\[[^\]]*\]")
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_SLUG_STRIP_RE = re.compile(r"[^\w \-]")

_PYDANTIC_DEP_RE = re.compile(r"^pydantic(?:$|[\s\[=<>!~;@])", re.IGNORECASE)

_CI_USES_RE = re.compile(r"^\s*(?:-\s*)?uses\s*:\s*['\"]?([^'\"\s#]+)['\"]?")
_CI_SHA40_RE = re.compile(r"^[0-9a-fA-F]{40}$")
_CI_OFFICIAL_VERSION_TAG_RE = re.compile(r"^v\d+(?:\.\d+)*$")
_CI_UV_CMD_RE = re.compile(r"(?:^|[;&|][ \t]*|[ \t])uv[ \t]+(?:run|sync)\b")
_CI_NPM_INSTALL_RE = re.compile(r"(?:^|[;&|][ \t]*|[ \t])npm[ \t]+install\b")
_CI_GLOBAL_FLAG_RE = re.compile(r"(?:^|[ \t])(?:--global|-g)(?:$|[ \t])")
_CI_LOCKED_FLAG_RE = re.compile(r"(?:^|[ \t])(?:--locked|--frozen)(?:$|[ \t])")

_HARDCODED_HOME_RE = re.compile(r"(?<![A-Za-z0-9._-])/(?:Users|home)/[A-Za-z0-9._-]+/")


@dataclass(frozen=True, slots=True)
class Finding:
    check: CheckId
    rule: RuleId
    severity: Severity
    path: str
    line: int | None
    message: str


@dataclass(frozen=True, slots=True)
class CheckResult:
    check: CheckId
    status: CheckStatus
    files_scanned: int
    findings: tuple[Finding, ...]


@dataclass(frozen=True, slots=True)
class CheckOptions:
    max_agents_bytes: int
    exclude_globs: tuple[str, ...]
    diff_base: str | None = None


@dataclass(frozen=True, slots=True)
class RepoContext:
    root: Path
    files: tuple[str, ...]


CheckFn = Callable[[RepoContext, CheckOptions], CheckResult]


@dataclass(frozen=True, slots=True)
class CheckSpec:
    check: CheckId
    description: str
    run: CheckFn


def _matches_exclude_glob(rel_path: str, pattern: str) -> bool:
    normalized = pattern.strip()
    if not normalized:
        return False
    if normalized.endswith("/"):
        prefix = normalized.rstrip("/")
        if rel_path == prefix or rel_path.startswith(f"{prefix}/"):
            return True
        return prefix in PurePosixPath(rel_path).parts[:-1]
    if fnmatch.fnmatchcase(rel_path, normalized):
        return True
    try:
        return PurePosixPath(rel_path).match(normalized)
    except ValueError:
        return False


def _is_excluded_path(rel_path: str, exclude_globs: tuple[str, ...]) -> bool:
    parts = PurePosixPath(rel_path).parts
    if any(segment in EXCLUDED_DIR_NAMES for segment in parts[:-1]):
        return True
    return any(_matches_exclude_glob(rel_path, pattern) for pattern in exclude_globs)


def _resolve_in_repo(
    root: Path,
    candidate: Path,
    exclude_globs: tuple[str, ...] = (),
) -> Path | None:
    try:
        resolved = candidate.resolve()
        if not resolved.is_relative_to(root) or not resolved.is_file():
            return None
    except (OSError, RuntimeError):
        return None
    rel_resolved = resolved.relative_to(root).as_posix()
    if _is_excluded_path(rel_resolved, exclude_globs):
        return None
    return resolved


def _discover_git_files(
    root: Path,
    exclude_globs: tuple[str, ...] = (),
) -> list[str] | None:
    if not (root / ".git").exists():
        return None
    try:
        proc = subprocess.run(
            ["git", "-C", str(root), "ls-files", "-z"],
            capture_output=True,
            check=False,
        )
    except OSError:
        return None
    if proc.returncode != 0:
        return None
    raw_entries = proc.stdout.decode("utf-8", errors="surrogateescape").split("\0")
    files: list[str] = []
    for entry in raw_entries:
        if not entry or _is_excluded_path(entry, exclude_globs):
            continue
        if _resolve_in_repo(root, root / entry, exclude_globs) is not None:
            files.append(entry)
    return files


def _discover_walk_files(
    root: Path,
    exclude_globs: tuple[str, ...] = (),
) -> list[str]:
    files: list[str] = []
    for dirpath, dirnames, filenames in os.walk(root, topdown=True):
        dirnames[:] = sorted(d for d in dirnames if d not in EXCLUDED_DIR_NAMES)
        rel_dir = Path(dirpath).relative_to(root)
        for filename in sorted(filenames):
            rel_path = (
                (rel_dir / filename).as_posix() if rel_dir != Path(".") else filename
            )
            if _is_excluded_path(rel_path, exclude_globs):
                continue
            if _resolve_in_repo(root, root / rel_path, exclude_globs) is not None:
                files.append(rel_path)
    return files


def build_repo_context(root: Path, exclude_globs: tuple[str, ...] = ()) -> RepoContext:
    resolved = root.expanduser().resolve()
    raw_files = _discover_git_files(resolved, exclude_globs)
    if raw_files is None:
        raw_files = _discover_walk_files(resolved, exclude_globs)
    filtered = sorted(
        rel for rel in raw_files if not _is_excluded_path(rel, exclude_globs)
    )
    return RepoContext(root=resolved, files=tuple(filtered))


def _read_text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def _copy_json_string(text: str, index: int, out: list[str]) -> int:
    length = len(text)
    out.append(text[index])
    index += 1
    escaped = False
    while index < length:
        ch = text[index]
        out.append(ch)
        index += 1
        if escaped:
            escaped = False
        elif ch == "\\":
            escaped = True
        elif ch == '"':
            break
    return index


def _strip_jsonc_comments(text: str) -> str:
    no_comments: list[str] = []
    length = len(text)
    index = 0
    while index < length:
        ch = text[index]
        if ch == '"':
            index = _copy_json_string(text, index, no_comments)
        elif ch == "/" and text.startswith("//", index):
            end = text.find("\n", index + 2)
            index = length if end == -1 else end
        elif ch == "/" and text.startswith("/*", index):
            end = text.find("*/", index + 2)
            stop = length if end == -1 else end + 2
            no_comments.extend("\n" * text[index + 2 : stop].count("\n"))
            index = stop
        else:
            no_comments.append(ch)
            index += 1
    return "".join(no_comments)


def strip_jsonc(text: str) -> str:
    """Strip // and /* */ comments and trailing commas outside string literals."""
    cleaned = _strip_jsonc_comments(text)
    result: list[str] = []
    clen = len(cleaned)
    pos = 0
    while pos < clen:
        ch = cleaned[pos]
        if ch == '"':
            pos = _copy_json_string(cleaned, pos, result)
            continue
        if ch == ",":
            look = pos + 1
            while look < clen and cleaned[look] in " \t\r\n":
                look += 1
            if look < clen and cleaned[look] in "]}":
                pos += 1
                continue
        result.append(ch)
        pos += 1
    return "".join(result)


def _finalize_result(
    check: CheckId,
    files_scanned: int,
    findings: list[Finding],
) -> CheckResult:
    ordered = tuple(
        sorted(
            findings,
            key=lambda item: (item.path, item.line or 0, item.rule, item.message),
        )
    )
    if files_scanned == 0 and not ordered:
        status: CheckStatus = "skipped"
    elif any(item.severity == "error" for item in ordered):
        status = "failed"
    else:
        status = "passed"
    return CheckResult(
        check=check,
        status=status,
        files_scanned=files_scanned,
        findings=ordered,
    )
