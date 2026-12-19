"""Diff-aware AI lint guard and shared config/lexing helpers for repo-hygiene."""

from __future__ import annotations

import io
import json
import re
import shlex
import subprocess
import tokenize
import tomllib
from collections import Counter
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Literal

from _hygiene_model import Finding, RuleId, Severity, _is_excluded_path, strip_jsonc

BlockKind = Literal["continue-on-error", "run", "other"]


@dataclass(frozen=True, slots=True)
class WorkflowBlock:
    kind: BlockKind
    line_no: int
    commands: tuple[tuple[int, str], ...]
    folded: bool = False


JS_TS_SUFFIXES: frozenset[str] = frozenset(
    {".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs"}
)
_JS_REGEX_PREFIX_WORDS: frozenset[str] = frozenset(
    {
        "return",
        "case",
        "throw",
        "in",
        "of",
        "typeof",
        "void",
        "delete",
        "new",
        "yield",
        "await",
    }
)
_PY_CODE_MASK_TOKENS: frozenset[int] = frozenset(
    tok_id
    for tok_id in (
        tokenize.COMMENT,
        tokenize.STRING,
        getattr(tokenize, "FSTRING_START", None),
        getattr(tokenize, "FSTRING_MIDDLE", None),
        getattr(tokenize, "FSTRING_END", None),
    )
    if isinstance(tok_id, int)
)
_RUFF_PL_SUBCATEGORIES: frozenset[str] = frozenset({"PLC", "PLE", "PLR", "PLW"})
_DEFAULT_RUFF_MAX_COMPLEXITY = 10

_RUFF_CODE_RE = re.compile(r"^([A-Z]+)([0-9]+)$")
_HUNK_HEADER_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")

_PY_BARE_TYPE_IGNORE_RE = re.compile(
    r"#\s*type:\s*ignore(?!(?:\[[^\]]*\S[^\]]*\]))(?:\s|$|#|\[)"
)
_PY_CODED_TYPE_IGNORE_RE = re.compile(r"#\s*type:\s*ignore\[[^\]]*\S[^\]]*\]")
_PY_BARE_NOQA_RE = re.compile(
    r"#\s*(?:(?:flake8|ruff)\s*:\s*)?(?i:noqa)(?!\s*:\s*[A-Za-z0-9])(?:\s|$|#)"
)
_PY_CODED_NOQA_RE = re.compile(
    r"#\s*(?:(?:flake8|ruff)\s*:\s*)?(?i:noqa)\s*:\s*[A-Za-z0-9]"
)

_JS_TS_SUPPRESS_RE = re.compile(r"@ts-(?:ignore|nocheck)\b")
_JS_TS_EXPECT_ERROR_RE = re.compile(r"@ts-expect-error\b")
_JS_BARE_ESLINT_RE = re.compile(
    r"^\*?\s*eslint-disable(?:-next-line|-line)?(?=$|\s)\s*(?:--.*)?$"
)
_JS_CODED_ESLINT_RE = re.compile(
    r"^\*?\s*eslint-disable(?:-next-line|-line)?\s+(?!--)\S+"
)

_PY_UNCONDITIONAL_SKIP_RE = re.compile(
    r"(?:@\s*(?:pytest\.mark|unittest)\.skip\b|\bpytest\.skip\s*\()"
)
_PY_CONDITIONAL_SKIP_RE = re.compile(
    r"(?:@\s*pytest\.mark\.skipif\b|@\s*unittest\.skip(?:If|Unless)\b|\.skipTest\s*\()"
)
_JS_SKIP_FOCUS_RE = re.compile(
    r"(?:\b(?:it|test|describe)\.(?:skip|only)\s*\(|\b(?:xit|xtest|xdescribe|fit|fdescribe)\s*\()"
)

CI_CONTINUE_ON_ERROR_RE = re.compile(
    r"^\s*(?:-\s*)?continue-on-error\s*:\s*true(?:\s*(?:#.*)?)$",
    re.IGNORECASE,
)
CI_RUN_RE = re.compile(r"^([ \t]*(?:-[ \t]+)?)run[ \t]*:[ \t]*(.*)$")
CI_BLOCK_SCALAR_RE = re.compile(r"^[|>][+-]?[0-9]?(?:[ \t]*(?:#.*)?)?$")
CI_MASK_FAILURE_RE = re.compile(r"\|\|[ \t]*(?:true|:)(?:[ \t;\)&]|$)")


def ruff_rule_matches(selector: str, code: str) -> bool:
    """Return True if Ruff selector covers code (or broader category)."""
    sel = selector.strip()
    if not sel:
        return False
    if sel in {"ALL", code} or (sel == "PL" and code in _RUFF_PL_SUBCATEGORIES):
        return True
    code_match = _RUFF_CODE_RE.match(code)
    if code_match is None:
        return False
    alpha, digits = code_match.group(1), code_match.group(2)
    if sel == alpha or (sel == "PL" and alpha.startswith("PL")):
        return True
    sel_digits = sel[len(alpha) :] if sel.startswith(alpha) else ""
    return bool(sel_digits) and sel_digits.isdigit() and digits.startswith(sel_digits)


def ruff_rule_sets(ruff: dict[str, object] | None) -> tuple[set[str], set[str]]:
    """Return (selected_rules, ignored_rules) from [tool.ruff] and [tool.ruff.lint]."""
    if ruff is None:
        return set(), set()
    ruff_lint = as_dict(ruff.get("lint"))
    selected = (
        set(as_str_list(ruff.get("select")))
        | set(as_str_list(ruff.get("extend-select")))
        | (
            set(as_str_list(ruff_lint.get("select")))
            if ruff_lint is not None
            else set()
        )
        | (
            set(as_str_list(ruff_lint.get("extend-select")))
            if ruff_lint is not None
            else set()
        )
    )
    ignored = set(as_str_list(ruff.get("ignore"))) | (
        set(as_str_list(ruff_lint.get("ignore"))) if ruff_lint is not None else set()
    )
    return selected, ignored


def mypy_plugins(mypy_cfg: dict[str, object] | None) -> list[str]:
    """Extract normalized mypy plugin names from list or comma-separated string."""
    if mypy_cfg is None:
        return []
    raw_plugins = mypy_cfg.get("plugins")
    if isinstance(raw_plugins, str):
        return [part.strip() for part in raw_plugins.split(",") if part.strip()]
    return as_str_list(raw_plugins)


def _js_allows_regex(text: str, slash_index: int) -> bool:
    if slash_index > 0 and text[slash_index - 1] == "<":
        return False
    pos = slash_index - 1
    while pos >= 0 and text[pos] in " \t\r\n":
        pos -= 1
    if pos < 0:
        return True
    prev = text[pos]
    if prev in "=(,[{:;!?&|+-*%^~<>":
        return True
    if prev.isalnum() or prev in "_$":
        end = pos + 1
        while pos >= 0 and (text[pos].isalnum() or text[pos] in "_$"):
            pos -= 1
        return text[pos + 1 : end] in _JS_REGEX_PREFIX_WORDS
    return False


def _scan_js_string(text: str, start: int, quote: str, line_no: int) -> tuple[int, int]:
    length = len(text)
    index = start + 1
    while index < length:
        sc = text[index]
        if sc == "\\" and index + 1 < length:
            if text[index + 1] == "\n":
                line_no += 1
            index += 2
            continue
        if sc == "\n":
            line_no += 1
            if quote != "`":
                return index + 1, line_no
        if sc == quote:
            return index + 1, line_no
        index += 1
    return index, line_no


def _scan_js_regex(text: str, start: int) -> int | None:
    length = len(text)
    scan = start + 1
    in_class = False
    while scan < length and text[scan] != "\n":
        rc = text[scan]
        if rc == "\\" and scan + 1 < length:
            scan += 2
            continue
        if rc == "[":
            in_class = True
        elif rc == "]":
            in_class = False
        elif rc == "/" and not in_class:
            scan += 1
            while scan < length and text[scan].isalpha():
                scan += 1
            return scan
        scan += 1
    return None


def _scan_js_block_comment(text: str, start: int, line_no: int) -> tuple[int, int]:
    length = len(text)
    scan = start + 2
    while scan < length:
        if text[scan] == "*" and scan + 1 < length and text[scan + 1] == "/":
            return scan + 2, line_no
        if text[scan] == "\n":
            line_no += 1
        scan += 1
    return scan, line_no


def _iter_js_tokens(text: str) -> Iterator[tuple[str, int, int, int]]:
    length = len(text)
    index = 0
    line_no = 1
    while index < length:
        ch = text[index]
        if ch == "\n":
            line_no += 1
            index += 1
            continue
        if ch in ('"', "'", "`"):
            start_line = line_no
            end_idx, line_no = _scan_js_string(text, index, ch, line_no)
            yield "string", index, end_idx, start_line
            index = end_idx
            continue
        if ch == "/" and text.startswith("//", index):
            end = text.find("\n", index + 2)
            end_idx = length if end == -1 else end
            yield "comment_line", index, end_idx, line_no
            index = end_idx
            continue
        if ch == "/" and text.startswith("/*", index):
            block_start_line = line_no
            end_idx, line_no = _scan_js_block_comment(text, index, line_no)
            yield "comment_block", index, end_idx, block_start_line
            index = end_idx
            continue
        if ch == "/" and _js_allows_regex(text, index):
            regex_end = _scan_js_regex(text, index)
            if regex_end is not None:
                yield "regex", index, regex_end, line_no
                index = regex_end
                continue
        index += 1


def iter_js_comment_lines(text: str) -> Iterator[tuple[int, str]]:
    """Yield (1-based line_no, comment_text) for JS/TS line and block comments."""
    for kind, start, end, start_line in _iter_js_tokens(text):
        if kind == "comment_line":
            yield start_line, text[start + 2 : end]
        elif kind == "comment_block":
            has_close = end - start >= 4 and text[end - 2 : end] == "*/"
            inner_end = end - 2 if has_close else end
            for offset, block_line in enumerate(
                text[start + 2 : inner_end].splitlines()
            ):
                yield start_line + offset, block_line


def _strip_js_comments_and_strings(text: str) -> list[str]:
    normalized = text.replace("\r\n", "\n")
    chars = list(normalized)
    for _kind, start, end, _line in _iter_js_tokens(normalized):
        for idx in range(start, end):
            if chars[idx] != "\n":
                chars[idx] = " "
    return "".join(chars).split("\n")


def parse_toml(text: str) -> dict[str, object]:
    """Parse TOML text using stdlib tomllib."""
    return dict(tomllib.loads(text))


def as_dict(value: object) -> dict[str, object] | None:
    return value if isinstance(value, dict) else None


def as_str_list(value: object) -> list[str]:
    if isinstance(value, list):
        return [item for item in value if isinstance(item, str)]
    return []


def iter_py_comment_suppressions(
    text: str,
    *,
    include_coded: bool,
) -> Iterator[tuple[int, RuleId, Severity, str]]:
    """Yield (line_no, rule, severity, message) for Python inline suppressions."""
    try:
        tokens = tokenize.generate_tokens(io.StringIO(text).readline)
        for token in tokens:
            if token.type != tokenize.COMMENT:
                continue
            line_no = token.start[0]
            comment = token.string
            if _PY_BARE_TYPE_IGNORE_RE.search(comment) is not None:
                yield (
                    line_no,
                    "VERIFY-R03",
                    "error",
                    "bare type-ignore suppression without error code",
                )
            elif include_coded and _PY_CODED_TYPE_IGNORE_RE.search(comment) is not None:
                yield (
                    line_no,
                    "VERIFY-A07",
                    "warning",
                    "added coded type-ignore suppression in diff",
                )
            if _PY_BARE_NOQA_RE.search(comment) is not None:
                yield (
                    line_no,
                    "VERIFY-R03",
                    "error",
                    "bare noqa suppression without rule code",
                )
            elif include_coded and _PY_CODED_NOQA_RE.search(comment) is not None:
                yield (
                    line_no,
                    "VERIFY-A07",
                    "warning",
                    "added coded noqa suppression in diff",
                )
    except (tokenize.TokenError, IndentationError):
        return


def iter_js_comment_suppressions(
    text: str,
    *,
    include_coded: bool,
) -> Iterator[tuple[int, RuleId, Severity, str]]:
    """Yield (line_no, rule, severity, message) for JS/TS inline suppressions."""
    for line_no, comment_line in iter_js_comment_lines(text):
        stripped = comment_line.strip()
        ts_match = _JS_TS_SUPPRESS_RE.search(stripped)
        if ts_match is not None:
            yield (
                line_no,
                "VERIFY-R03",
                "error",
                f"TypeScript suppression directive '{ts_match.group(0)}'",
            )
        elif include_coded and _JS_TS_EXPECT_ERROR_RE.search(stripped) is not None:
            yield (
                line_no,
                "VERIFY-A07",
                "warning",
                "added '@ts-expect-error' suppression in diff",
            )
        if _JS_BARE_ESLINT_RE.search(stripped) is not None:
            yield (
                line_no,
                "VERIFY-R03",
                "error",
                "bare eslint-disable suppression without rule name",
            )
        elif include_coded and _JS_CODED_ESLINT_RE.search(stripped) is not None:
            yield (
                line_no,
                "VERIFY-A07",
                "warning",
                "added eslint-disable suppression in diff",
            )


def unquote_yaml_scalar(value: str) -> str:
    """Unquote a single-line YAML quoted scalar when trailing content is absent or comment."""
    if not value:
        return value
    if value[0] == '"':
        out: list[str] = []
        idx = 1
        length = len(value)
        escapes = {"n": "\n", "t": "\t", "r": "\r", '"': '"', "\\": "\\"}
        while idx < length:
            ch = value[idx]
            if ch == "\\" and idx + 1 < length:
                nxt = value[idx + 1]
                out.append(escapes.get(nxt, nxt))
                idx += 2
                continue
            if ch == '"':
                tail = value[idx + 1 :].lstrip(" \t")
                return "".join(out) if (not tail or tail.startswith("#")) else value
            out.append(ch)
            idx += 1
        return value
    if value[0] == "'":
        out = []
        idx = 1
        length = len(value)
        while idx < length:
            if value[idx] == "'":
                if idx + 1 < length and value[idx + 1] == "'":
                    out.append("'")
                    idx += 2
                    continue
                tail = value[idx + 1 :].lstrip(" \t")
                return "".join(out) if (not tail or tail.startswith("#")) else value
            out.append(value[idx])
            idx += 1
        return value
    return value


def _scan_shell_quoted(command: str, start: int, quote: str) -> int:
    idx = start + 1
    length = len(command)
    if quote == "'":
        end = command.find("'", idx)
        return length if end == -1 else end + 1
    while idx < length:
        ch = command[idx]
        if ch == "\\" and idx + 1 < length:
            idx += 2
            continue
        if ch == '"':
            return idx + 1
        idx += 1
    return length


def strip_and_mask_shell(command: str) -> str:
    """Mask single/double quoted shell substrings with spaces and strip # comments."""
    out: list[str] = []
    idx = 0
    length = len(command)
    while idx < length:
        ch = command[idx]
        if ch == "\\" and idx + 1 < length:
            out.append(ch)
            out.append(command[idx + 1])
            idx += 2
        elif ch in ('"', "'"):
            end_idx = _scan_shell_quoted(command, idx, ch)
            out.append(" " * (end_idx - idx))
            idx = end_idx
        elif ch == "#" and (idx == 0 or command[idx - 1] in " \t"):
            break
        else:
            out.append(ch)
            idx += 1
    return "".join(out)


def collect_shell_commands(
    commands: Sequence[tuple[int, str]],
    *,
    folded: bool = False,
) -> list[tuple[int, tuple[int, ...], str]]:
    """Join multi-line shell continuations/folded blocks while preserving constituent lines."""
    joined: list[tuple[int, tuple[int, ...], str]] = []
    buf_lines: list[int] = []
    buf_parts: list[str] = []
    for line_no, raw_cmd in commands:
        cleaned = strip_and_mask_shell(raw_cmd).rstrip()
        if not cleaned.strip():
            if buf_lines:
                joined.append((buf_lines[0], tuple(buf_lines), " ".join(buf_parts)))
                buf_lines = []
                buf_parts = []
            continue
        buf_lines.append(line_no)
        if cleaned.endswith("\\"):
            buf_parts.append(cleaned[:-1].strip())
        elif folded:
            buf_parts.append(cleaned.strip())
        else:
            buf_parts.append(cleaned.strip())
            joined.append((buf_lines[0], tuple(buf_lines), " ".join(buf_parts)))
            buf_lines = []
            buf_parts = []
    if buf_lines:
        joined.append((buf_lines[0], tuple(buf_lines), " ".join(buf_parts)))
    return joined


def _classify_workflow_line(
    line_no: int,
    line: str,
) -> WorkflowBlock | tuple[bool, int] | None:
    if CI_CONTINUE_ON_ERROR_RE.match(line) is not None:
        return WorkflowBlock("continue-on-error", line_no, ())
    run_match = CI_RUN_RE.match(line)
    if run_match is None:
        return WorkflowBlock("other", line_no, ((line_no, line),))
    prefix, value = run_match.group(1), run_match.group(2).strip()
    if CI_BLOCK_SCALAR_RE.match(value) is not None:
        return value.startswith(">"), len(prefix)
    if value:
        cmds = tuple(
            (line_no, part) for part in unquote_yaml_scalar(value).splitlines()
        )
        return WorkflowBlock("run", line_no, cmds)
    return None


def iter_workflow_ci_blocks(content: str) -> Iterator[WorkflowBlock]:
    """Yield WorkflowBlock entries outside YAML comments."""
    in_run_block = False
    run_block_folded = False
    run_base_indent = 0
    block_commands: list[tuple[int, str]] = []
    block_start_line = 0

    for line_no, line in enumerate(content.splitlines(), start=1):
        stripped = line.strip()
        if in_run_block:
            indent = len(line) - len(line.lstrip(" \t"))
            if not stripped or indent > run_base_indent:
                block_commands.append((line_no, stripped))
                continue
            if block_commands:
                yield WorkflowBlock(
                    "run", block_start_line, tuple(block_commands), run_block_folded
                )
                block_commands.clear()
            in_run_block = False

        if not stripped or stripped.startswith("#"):
            continue

        classified = _classify_workflow_line(line_no, line)
        if isinstance(classified, tuple):
            in_run_block = True
            run_block_folded, run_base_indent = classified
            block_start_line = line_no
        elif classified is not None:
            yield classified

    if block_commands:
        yield WorkflowBlock(
            "run", block_start_line, tuple(block_commands), run_block_folded
        )


def _is_test_file(rel: str) -> bool:
    posix = PurePosixPath(rel)
    if "tests" in posix.parts[:-1]:
        return True
    name = posix.name
    suffix = posix.suffix.lower()
    if suffix == ".py":
        return name.startswith("test_") or name.lower().endswith("_test.py")
    if suffix in JS_TS_SUFFIXES:
        lower_name = name.lower()
        return lower_name.endswith(
            tuple(f".test{ext}" for ext in JS_TS_SUFFIXES)
        ) or lower_name.endswith(tuple(f".spec{ext}" for ext in JS_TS_SUFFIXES))
    return False


def _strip_py_comments_and_strings(text: str) -> dict[int, str]:
    normalized = text.replace("\r\n", "\n")
    raw_lines = normalized.split("\n")
    grid = [list(row) for row in raw_lines]
    tokenized_end = 0
    try:
        for tok in tokenize.generate_tokens(io.StringIO(normalized).readline):
            tokenized_end = max(tokenized_end, tok.end[0])
            if tok.type not in _PY_CODE_MASK_TOKENS:
                continue
            sl, sc = tok.start
            el, ec = tok.end
            for ln in range(sl, el + 1):
                if ln < 1 or ln > len(grid):
                    continue
                row = grid[ln - 1]
                col_start = sc if ln == sl else 0
                col_end = ec if ln == el else len(row)
                for idx in range(col_start, min(col_end, len(row))):
                    row[idx] = " "
    except (tokenize.TokenError, IndentationError):
        return {ln: "".join(grid[ln - 1]) for ln in range(1, tokenized_end)}
    return {ln: "".join(row) for ln, row in enumerate(grid, start=1)}


def _check_py_test_skips(rel: str, text: str, added: set[int]) -> list[Finding]:
    findings: list[Finding] = []
    stripped_lines = _strip_py_comments_and_strings(text)
    for line_no in sorted(added):
        code_line = stripped_lines.get(line_no)
        if not code_line:
            continue
        if _PY_UNCONDITIONAL_SKIP_RE.search(code_line) is not None:
            findings.append(
                Finding(
                    check="diff",
                    rule="VERIFY-A07",
                    severity="error",
                    path=rel,
                    line=line_no,
                    message="added unconditional Python test skip in diff",
                )
            )
        if _PY_CONDITIONAL_SKIP_RE.search(code_line) is not None:
            findings.append(
                Finding(
                    check="diff",
                    rule="VERIFY-A07",
                    severity="warning",
                    path=rel,
                    line=line_no,
                    message="added conditional Python test skip in diff",
                )
            )
    return findings


def _check_js_test_skips(rel: str, text: str, added: set[int]) -> list[Finding]:
    findings: list[Finding] = []
    stripped_lines = _strip_js_comments_and_strings(text)
    for line_no in sorted(added):
        if line_no < 1 or line_no > len(stripped_lines):
            continue
        code_line = stripped_lines[line_no - 1]
        if _JS_SKIP_FOCUS_RE.search(code_line) is not None:
            findings.append(
                Finding(
                    check="diff",
                    rule="VERIFY-A07",
                    severity="error",
                    path=rel,
                    line=line_no,
                    message="added JS/TS test skip or focus directive in diff",
                )
            )
    return findings


def ruff_mccabe_max_complexity(ruff: dict[str, object] | None) -> int | None:
    if ruff is None:
        return None
    lint_cfg = as_dict(ruff.get("lint"))
    for container in (lint_cfg, ruff):
        if container is None:
            continue
        mccabe = as_dict(container.get("mccabe"))
        if mccabe is None:
            continue
        raw = mccabe.get("max-complexity")
        if isinstance(raw, int) and not isinstance(raw, bool):
            return raw
    return None


def _extract_pytest_filter_counts(
    tool: dict[str, object] | None,
) -> Counter[tuple[str, str]]:
    if tool is None:
        return Counter()
    pytest_cfg = as_dict(tool.get("pytest"))
    ini = as_dict(pytest_cfg.get("ini_options")) if pytest_cfg is not None else None
    if ini is None:
        return Counter()
    raw = ini.get("addopts")
    if isinstance(raw, str):
        try:
            tokens = shlex.split(raw)
        except ValueError:
            tokens = raw.split()
    else:
        tokens = as_str_list(raw)

    counts: Counter[tuple[str, str]] = Counter()
    idx = 0
    while idx < len(tokens):
        tok = tokens[idx]
        if tok in ("-k", "--deselect", "--ignore"):
            val = tokens[idx + 1] if idx + 1 < len(tokens) else ""
            counts[(tok, val)] += 1
            idx += 2
            continue
        if tok.startswith("--deselect="):
            counts[("--deselect", tok.split("=", 1)[1])] += 1
        elif tok.startswith("--ignore="):
            counts[("--ignore", tok.split("=", 1)[1])] += 1
        elif tok.startswith("-k") and len(tok) > 2:
            counts[("-k", tok[2:])] += 1
        idx += 1
    return counts


def _diff_mypy(
    rel: str,
    base_tool: dict[str, object],
    head_tool: dict[str, object] | None,
) -> list[Finding]:
    findings: list[Finding] = []
    base_mypy = as_dict(base_tool.get("mypy"))
    if base_mypy is None:
        return findings
    head_mypy = as_dict(head_tool.get("mypy")) if head_tool is not None else None
    if base_mypy.get("strict") is True and (
        head_mypy is None or head_mypy.get("strict") is not True
    ):
        findings.append(
            Finding(
                check="diff",
                rule="VERIFY-A07",
                severity="error",
                path=rel,
                line=None,
                message="[tool.mypy] strict weakened from true",
            )
        )
    if "pydantic.mypy" in mypy_plugins(
        base_mypy
    ) and "pydantic.mypy" not in mypy_plugins(head_mypy):
        findings.append(
            Finding(
                check="diff",
                rule="VERIFY-A07",
                severity="error",
                path=rel,
                line=None,
                message='[tool.mypy] removed "pydantic.mypy" plugin',
            )
        )
    return findings


def _diff_ruff(
    rel: str,
    base_tool: dict[str, object],
    head_tool: dict[str, object] | None,
) -> list[Finding]:
    findings: list[Finding] = []
    base_ruff = as_dict(base_tool.get("ruff"))
    head_ruff = as_dict(head_tool.get("ruff")) if head_tool is not None else None
    base_select, base_ignore = ruff_rule_sets(base_ruff)
    head_select, head_ignore = ruff_rule_sets(head_ruff)

    findings.extend(
        Finding(
            check="diff",
            rule="VERIFY-A07",
            severity="error",
            path=rel,
            line=None,
            message=f"[tool.ruff] removed selected rule '{removed}'",
        )
        for removed in sorted(base_select)
        if not any(ruff_rule_matches(sel, removed) for sel in head_select)
    )

    findings.extend(
        Finding(
            check="diff",
            rule="VERIFY-A07",
            severity="error",
            path=rel,
            line=None,
            message=f"[tool.ruff] added ignored rule '{added_ign}'",
        )
        for added_ign in sorted(head_ignore)
        if not any(ruff_rule_matches(ign, added_ign) for ign in base_ignore)
    )

    base_c901_active = any(
        ruff_rule_matches(sel, "C901") for sel in base_select
    ) and not any(ruff_rule_matches(ign, "C901") for ign in base_ignore)
    if base_ruff is not None:
        base_max = ruff_mccabe_max_complexity(base_ruff)
        head_max = ruff_mccabe_max_complexity(head_ruff)
        if base_max is not None or base_c901_active:
            effective_base = (
                base_max if base_max is not None else _DEFAULT_RUFF_MAX_COMPLEXITY
            )
            if head_max is not None and head_max > effective_base:
                findings.append(
                    Finding(
                        check="diff",
                        rule="VERIFY-A07",
                        severity="error",
                        path=rel,
                        line=None,
                        message=(
                            f"[tool.ruff] mccabe max-complexity raised from "
                            f"{effective_base} to {head_max}"
                        ),
                    )
                )
            elif (
                base_max is not None
                and head_max is None
                and base_max <= _DEFAULT_RUFF_MAX_COMPLEXITY
            ):
                findings.append(
                    Finding(
                        check="diff",
                        rule="VERIFY-A07",
                        severity="error",
                        path=rel,
                        line=None,
                        message=f"[tool.ruff] mccabe max-complexity ({base_max}) removed",
                    )
                )
    return findings


def _diff_pyproject(rel: str, base_text: str, head_text: str) -> list[Finding]:
    try:
        base_data = parse_toml(base_text)
        head_data = parse_toml(head_text)
    except (ValueError, RecursionError):
        return []
    base_tool = as_dict(base_data.get("tool"))
    head_tool = as_dict(head_data.get("tool"))
    findings: list[Finding] = []
    if base_tool is not None:
        findings.extend(_diff_mypy(rel, base_tool, head_tool))
    findings.extend(_diff_ruff(rel, base_tool or {}, head_tool))

    base_filters = _extract_pytest_filter_counts(base_tool)
    head_filters = _extract_pytest_filter_counts(head_tool)
    for (flag, val), count in sorted((head_filters - base_filters).items()):
        if count <= 0:
            continue
        detail = f"{flag} {val}".strip()
        findings.append(
            Finding(
                check="diff",
                rule="VERIFY-A07",
                severity="error",
                path=rel,
                line=None,
                message=f"[tool.pytest.ini_options] added addopts filter '{detail}'",
            )
        )
    return findings


def _diff_tsconfig(
    rel: str,
    base_text: str,
    head_text: str,
) -> list[Finding]:
    try:
        base_data = as_dict(json.loads(strip_jsonc(base_text)))
        head_data = as_dict(json.loads(strip_jsonc(head_text)))
    except (ValueError, RecursionError):
        return []
    if base_data is None or head_data is None:
        return []
    base_opts = as_dict(base_data.get("compilerOptions"))
    if base_opts is None:
        return []
    head_opts = as_dict(head_data.get("compilerOptions"))
    return [
        Finding(
            check="diff",
            rule="VERIFY-A07",
            severity="error",
            path=rel,
            line=None,
            message=f"compilerOptions.{option} weakened from true",
        )
        for option in ("strict", "noUncheckedIndexedAccess")
        if base_opts.get(option) is True
        and (head_opts is None or head_opts.get(option) is not True)
    ]


def _diff_workflow(rel: str, text: str, added: set[int]) -> list[Finding]:
    if not added:
        return []
    findings: list[Finding] = []
    for block in iter_workflow_ci_blocks(text):
        if block.kind == "continue-on-error":
            if block.line_no in added:
                findings.append(
                    Finding(
                        check="diff",
                        rule="VERIFY-R08",
                        severity="error",
                        path=rel,
                        line=block.line_no,
                        message="workflow diff adds continue-on-error: true",
                    )
                )
            continue
        if block.kind == "other":
            continue
        for _first_line, line_nos, cmd in collect_shell_commands(
            block.commands, folded=block.folded
        ):
            added_cmd_lines = [ln for ln in line_nos if ln in added]
            if not added_cmd_lines:
                continue
            if CI_MASK_FAILURE_RE.search(cmd) is not None:
                findings.append(
                    Finding(
                        check="diff",
                        rule="VERIFY-R08",
                        severity="error",
                        path=rel,
                        line=max(added_cmd_lines),
                        message="workflow diff masks shell failures with '|| true' or '|| :'",
                    )
                )
    return findings


def _is_workflow_path(rel: str) -> bool:
    parts = PurePosixPath(rel).parts
    return (
        len(parts) == 3
        and parts[0] == ".github"
        and parts[1] == "workflows"
        and parts[2].lower().endswith((".yml", ".yaml"))
    )


def _is_tsconfig_name(name: str) -> bool:
    return name == "tsconfig.json" or (
        name.startswith("tsconfig.") and name.endswith(".json")
    )


def _resolve_merge_base(root: Path, base_ref: str) -> str:
    if not (root / ".git").exists():
        raise ValueError(f"not a git repository: {root}")
    if (
        not base_ref
        or not base_ref.strip()
        or "\0" in base_ref
        or base_ref.startswith("-")
    ):
        raise ValueError(f"invalid --diff base ref: {base_ref!r}")
    try:
        proc = subprocess.run(
            ["git", "-C", str(root), "merge-base", base_ref, "HEAD"],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError as error:
        raise ValueError(
            f"failed to resolve git merge-base for {base_ref!r}: {error}"
        ) from error
    if proc.returncode != 0 or not proc.stdout.strip():
        detail = proc.stderr.strip() or f"cannot resolve merge-base for '{base_ref}'"
        raise ValueError(detail)
    return proc.stdout.strip()


def _git_show_text(root: Path, rev: str, rel: str) -> str | None:
    try:
        proc = subprocess.run(
            ["git", "-C", str(root), "show", f"{rev}:{rel}"],
            capture_output=True,
            check=False,
        )
    except OSError:
        return None
    if proc.returncode != 0:
        return None
    return proc.stdout.decode("utf-8", errors="replace")


def _resolve_diff_target(
    root: Path,
    target: str,
    exclude_globs: tuple[str, ...],
) -> str | None:
    if target == "/dev/null" or not target.startswith("b/"):
        return None
    rel = target[2:].removesuffix("\t")
    if _is_excluded_path(rel, exclude_globs):
        return None
    try:
        resolved = (root / rel).resolve()
    except (OSError, RuntimeError):
        return None
    if not resolved.is_relative_to(root) or not resolved.is_file():
        return None
    if _is_excluded_path(resolved.relative_to(root).as_posix(), exclude_globs):
        return None
    return rel


def _run_git_diff(root: Path, merge_base: str) -> str:
    try:
        proc = subprocess.run(
            [
                "git",
                "-c",
                "core.quotepath=false",
                "-c",
                "diff.noprefix=false",
                "-c",
                "diff.mnemonicPrefix=false",
                "-C",
                str(root),
                "diff",
                "--src-prefix=a/",
                "--dst-prefix=b/",
                "--unified=0",
                "--no-color",
                "--no-ext-diff",
                merge_base,
            ],
            capture_output=True,
            check=False,
        )
    except OSError as error:
        raise ValueError(f"failed to run git diff: {error}") from error
    if proc.returncode != 0:
        detail = (
            proc.stderr.decode("utf-8", errors="replace").strip() or "git diff failed"
        )
        raise ValueError(detail)
    return proc.stdout.decode("utf-8", errors="replace")


def _consume_hunk_body_line(
    raw_line: str,
    old_rem: int,
    new_rem: int,
) -> tuple[bool, int, int]:
    if old_rem <= 0 and new_rem <= 0:
        return False, 0, 0
    if raw_line.startswith("-") and old_rem > 0:
        return True, old_rem - 1, new_rem
    if raw_line.startswith("+") and new_rem > 0:
        return True, old_rem, new_rem - 1
    if raw_line.startswith("\\"):
        return True, old_rem, new_rem
    return False, 0, 0


def _parse_changed_diff(
    root: Path,
    merge_base: str,
    exclude_globs: tuple[str, ...],
) -> tuple[set[str], dict[str, set[int]]]:
    changed_files: set[str] = set()
    added_lines: dict[str, set[int]] = {}
    current_file: str | None = None
    hunk_old_rem = 0
    hunk_new_rem = 0

    for raw_line in _run_git_diff(root, merge_base).splitlines():
        consumed, hunk_old_rem, hunk_new_rem = _consume_hunk_body_line(
            raw_line, hunk_old_rem, hunk_new_rem
        )
        if consumed:
            continue
        if raw_line.startswith("diff --git "):
            current_file = None
        elif raw_line.startswith("+++ "):
            current_file = _resolve_diff_target(root, raw_line[4:], exclude_globs)
            if current_file is not None:
                changed_files.add(current_file)
                added_lines.setdefault(current_file, set())
        elif (hunk_match := _HUNK_HEADER_RE.match(raw_line)) is not None:
            hunk_old_rem = (
                int(hunk_match.group(2)) if hunk_match.group(2) is not None else 1
            )
            new_start = int(hunk_match.group(3))
            hunk_new_rem = (
                int(hunk_match.group(4)) if hunk_match.group(4) is not None else 1
            )
            if current_file is not None and hunk_new_rem > 0:
                added_lines.setdefault(current_file, set()).update(
                    range(new_start, new_start + hunk_new_rem)
                )

    return changed_files, added_lines


def _inspect_added_source_lines(
    rel: str,
    suffix: str,
    text: str,
    added: set[int],
) -> list[Finding]:
    if not added:
        return []
    findings: list[Finding] = []
    if suffix == ".py":
        findings.extend(
            Finding(
                check="diff",
                rule=rule,
                severity=severity,
                path=rel,
                line=line_no,
                message=msg,
            )
            for line_no, rule, severity, msg in iter_py_comment_suppressions(
                text, include_coded=True
            )
            if line_no in added
        )
        if _is_test_file(rel):
            findings.extend(_check_py_test_skips(rel, text, added))
    elif suffix in JS_TS_SUFFIXES:
        findings.extend(
            Finding(
                check="diff",
                rule=rule,
                severity=severity,
                path=rel,
                line=line_no,
                message=msg,
            )
            for line_no, rule, severity, msg in iter_js_comment_suppressions(
                text, include_coded=True
            )
            if line_no in added
        )
        if _is_test_file(rel):
            findings.extend(_check_js_test_skips(rel, text, added))
    return findings


def _inspect_changed_file(
    resolved_root: Path,
    merge_base: str,
    rel: str,
    added: set[int],
) -> list[Finding]:
    try:
        text = (resolved_root / rel).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []

    posix = PurePosixPath(rel)
    findings = _inspect_added_source_lines(rel, posix.suffix.lower(), text, added)
    name = posix.name
    if name == "pyproject.toml":
        base_text = _git_show_text(resolved_root, merge_base, rel)
        if base_text is not None:
            findings.extend(_diff_pyproject(rel, base_text, text))
    elif _is_tsconfig_name(name):
        base_text = _git_show_text(resolved_root, merge_base, rel)
        if base_text is not None:
            findings.extend(_diff_tsconfig(rel, base_text, text))
    elif _is_workflow_path(rel):
        findings.extend(_diff_workflow(rel, text, added))
    return findings


def run_diff_guard(
    root: Path,
    base_ref: str,
    exclude_globs: tuple[str, ...] = (),
) -> tuple[int, list[Finding]]:
    """Inspect changes since merge-base(base_ref, HEAD) for hygiene regressions."""
    resolved_root = root.expanduser().resolve()
    merge_base = _resolve_merge_base(resolved_root, base_ref)
    changed_files, added_lines = _parse_changed_diff(
        resolved_root, merge_base, exclude_globs
    )

    findings: list[Finding] = []
    for rel in sorted(changed_files):
        findings.extend(
            _inspect_changed_file(
                resolved_root, merge_base, rel, added_lines.get(rel, set())
            )
        )

    findings.sort(
        key=lambda item: (
            item.path,
            item.line or 0,
            item.rule,
            item.severity,
            item.message,
        )
    )
    return len(changed_files), findings
