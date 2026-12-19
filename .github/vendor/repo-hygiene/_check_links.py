"""Markdown link, fence, heading anchor, and destination validation helpers."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote

from _hygiene_model import (
    _ATX_HEADING_RE,
    _FENCE_CLOSE_RE,
    _FENCE_OPEN_RE,
    _HTML_ID_RE,
    _HTML_TAG_RE,
    _MD_LINK_TEXT_RE,
    _MD_REF_LINK_TEXT_RE,
    _REF_DEF_RE,
    _SETEXT_UNDERLINE_RE,
    _SLUG_STRIP_RE,
    _URI_SCHEME_RE,
    CheckOptions,
    CheckResult,
    Finding,
    RepoContext,
    _finalize_result,
    _read_text,
)


def _iter_non_fenced_lines(text: str) -> Iterator[tuple[int, str]]:
    in_fence = False
    fence_char = ""
    fence_len = 0
    for line_no, line in enumerate(text.splitlines(), start=1):
        if in_fence:
            close_match = _FENCE_CLOSE_RE.match(line)
            if close_match is not None:
                marker = close_match.group(1)
                if marker[0] == fence_char and len(marker) >= fence_len:
                    in_fence = False
                    fence_char = ""
                    fence_len = 0
            continue
        open_match = _FENCE_OPEN_RE.match(line)
        if open_match is not None:
            marker, rest = open_match.group(1), open_match.group(2)
            if marker[0] != "`" or "`" not in rest:
                in_fence = True
                fence_char = marker[0]
                fence_len = len(marker)
                continue
        yield line_no, line


def _find_closing_backticks(chars: list[str], search: int, tick_count: int) -> int:
    length = len(chars)
    while search < length:
        if chars[search] != "`":
            search += 1
            continue
        cand_end = search
        while cand_end < length and chars[cand_end] == "`":
            cand_end += 1
        if cand_end - search == tick_count:
            return search
        search = cand_end
    return -1


def _mask_inline_code(line: str) -> str:
    chars = list(line)
    length = len(chars)
    index = 0
    while index < length:
        if chars[index] == "\\" and index + 1 < length:
            index += 2
            continue
        if chars[index] != "`":
            index += 1
            continue
        run_end = index
        while run_end < length and chars[run_end] == "`":
            run_end += 1
        tick_count = run_end - index
        close_start = _find_closing_backticks(chars, run_end, tick_count)
        if close_start != -1:
            span_end = close_start + tick_count
            for pos in range(index, span_end):
                chars[pos] = " "
            index = span_end
        else:
            index = run_end
    return "".join(chars)


def _is_valid_link_title_tail(tail: str) -> bool:
    stripped = tail.strip()
    if not stripped:
        return True
    return len(stripped) >= 2 and (
        (stripped[0] == '"' and stripped[-1] == '"')
        or (stripped[0] == "'" and stripped[-1] == "'")
        or (stripped[0] == "(" and stripped[-1] == ")")
    )


def _parse_reference_definition(line: str) -> str | None:
    match = _REF_DEF_RE.match(line)
    if match is None:
        return None
    rest = match.group(2).strip()
    if not rest:
        return None
    if rest.startswith("<"):
        close = rest.find(">")
        if close == -1:
            return None
        target = rest[1:close].strip()
        tail = rest[close + 1 :]
        return target if target and _is_valid_link_title_tail(tail) else None
    parts = rest.split(None, 1)
    target = parts[0]
    tail = parts[1] if len(parts) > 1 else ""
    if not _is_valid_link_title_tail(tail):
        return None
    return target


_MAX_INLINE_LINK_DEPTH = 32


def _parse_angle_destination(
    line: str, pos: int, length: int
) -> tuple[str, int] | None:
    pos += 1
    dest_chars: list[str] = []
    while pos < length and line[pos] != ">":
        if line[pos] == "\\" and pos + 1 < length:
            dest_chars.append(line[pos + 1])
            pos += 2
            continue
        if line[pos] == "<":
            return None
        dest_chars.append(line[pos])
        pos += 1
    if pos >= length or line[pos] != ">":
        return None
    close = _find_closing_paren_after_optional_title(line, pos + 1, length)
    return ("".join(dest_chars).strip(), close + 1) if close != -1 else None


def _parse_paren_destination(
    line: str, pos: int, length: int
) -> tuple[str, int] | None:
    dest_chars: list[str] = []
    paren_depth = 0
    while pos < length:
        ch = line[pos]
        if ch == "\\" and pos + 1 < length:
            dest_chars.append(line[pos + 1])
            pos += 2
            continue
        if ch == "(":
            paren_depth += 1
            if paren_depth > _MAX_INLINE_LINK_DEPTH:
                return None
            dest_chars.append(ch)
            pos += 1
            continue
        if ch == ")":
            if paren_depth == 0:
                return "".join(dest_chars).strip(), pos + 1
            paren_depth -= 1
            dest_chars.append(ch)
            pos += 1
            continue
        if ch in " \t":
            if paren_depth != 0:
                return None
            close = _find_closing_paren_after_optional_title(line, pos, length)
            return ("".join(dest_chars).strip(), close + 1) if close != -1 else None
        dest_chars.append(ch)
        pos += 1
    return None


def _parse_inline_destination(
    line: str,
    start: int,
    end: int | None = None,
) -> tuple[str, int] | None:
    """Parse the destination inside `(...)` starting right after `(`."""
    length = len(line) if end is None else end
    pos = start
    while pos < length and line[pos] in " \t":
        pos += 1
    if pos >= length:
        return None
    if line[pos] == ")":
        return "", pos + 1
    if line[pos] == "<":
        return _parse_angle_destination(line, pos, length)
    return _parse_paren_destination(line, pos, length)


def _find_closing_paren_after_optional_title(
    line: str,
    start: int,
    end: int | None = None,
) -> int:
    length = len(line) if end is None else end
    pos = start
    while pos < length and line[pos] in " \t":
        pos += 1
    if pos >= length:
        return -1
    if line[pos] == ")":
        return pos
    opener = line[pos]
    if opener not in ('"', "'", "("):
        return -1
    closer = ")" if opener == "(" else opener
    pos += 1
    while pos < length:
        ch = line[pos]
        if ch == "\\" and pos + 1 < length:
            pos += 2
            continue
        if opener == "(" and ch == "(":
            return -1
        if ch == closer:
            pos += 1
            while pos < length and line[pos] in " \t":
                pos += 1
            return pos if pos < length and line[pos] == ")" else -1
        pos += 1
    return -1


def _match_brackets(text: str) -> dict[int, int]:
    matches: dict[int, int] = {}
    stack: list[int] = []
    length = len(text)
    pos = 0
    while pos < length:
        ch = text[pos]
        if ch == "\\" and pos + 1 < length:
            pos += 2
            continue
        if ch == "[":
            stack.append(pos)
        elif ch == "]" and stack:
            matches[stack.pop()] = pos
        pos += 1
    return matches


@dataclass(slots=True)
class _LinkScan:
    masked: str
    bracket_match: dict[int, int]
    last_close_paren: int
    targets: list[str]


def _extract_inline_links_range(
    scan: _LinkScan, start: int, end: int, depth: int
) -> None:
    masked = scan.masked
    index = start
    while index < end:
        ch = masked[index]
        if ch == "\\" and index + 1 < end:
            index += 2
            continue
        if ch != "[":
            index += 1
            continue
        close_bracket = scan.bracket_match.get(index)
        if close_bracket is None or close_bracket >= end:
            index += 1
            continue
        if (
            close_bracket + 1 < end
            and masked[close_bracket + 1] == "("
            and close_bracket + 2 <= scan.last_close_paren
        ):
            parsed = _parse_inline_destination(masked, close_bracket + 2, end)
            if parsed is not None:
                target, next_pos = parsed
                if target:
                    scan.targets.append(target)
                # Also scan inside nested brackets (e.g., [![badge](img.svg)](doc.md)).
                if depth < _MAX_INLINE_LINK_DEPTH:
                    _extract_inline_links_range(
                        scan, index + 1, close_bracket, depth + 1
                    )
                index = next_pos
                continue
        index += 1


def _extract_inline_links(line: str) -> list[str]:
    masked = _mask_inline_code(line)
    scan = _LinkScan(
        masked=masked,
        bracket_match=_match_brackets(masked),
        last_close_paren=masked.rfind(")"),
        targets=[],
    )
    _extract_inline_links_range(scan, 0, len(masked), 0)
    return scan.targets


def _strip_emphasis_outside_code(text: str) -> str:
    cleaned: list[str] = []
    index = 0
    length = len(text)
    plain_start = 0
    while index < length:
        if text[index] == "`":
            tick_end = index
            while tick_end < length and text[tick_end] == "`":
                tick_end += 1
            ticks = text[index:tick_end]
            close_pos = text.find(ticks, tick_end)
            while close_pos != -1 and (
                (close_pos > tick_end and text[close_pos - 1] == "`")
                or (
                    close_pos + len(ticks) < length
                    and text[close_pos + len(ticks)] == "`"
                )
            ):
                close_pos = text.find(ticks, close_pos + 1)
            if close_pos != -1:
                if index > plain_start:
                    cleaned.append(
                        re.sub(r"(\*\*|__|\*|~~)", "", text[plain_start:index])
                    )
                code_inner = text[tick_end:close_pos]
                if (
                    len(code_inner) >= 2
                    and code_inner.startswith(" ")
                    and code_inner.endswith(" ")
                    and code_inner.strip(" ") != ""
                ):
                    code_inner = code_inner[1:-1]
                cleaned.append(code_inner)
                index = close_pos + len(ticks)
                plain_start = index
                continue
            index = tick_end
            continue
        index += 1
    if plain_start < length:
        cleaned.append(re.sub(r"(\*\*|__|\*|~~)", "", text[plain_start:]))
    return "".join(cleaned)


def _github_slug(heading_text: str) -> str:
    text = _MD_LINK_TEXT_RE.sub(r"\1", heading_text)
    text = _MD_REF_LINK_TEXT_RE.sub(r"\1", text)
    text = _HTML_TAG_RE.sub("", text)
    text = _strip_emphasis_outside_code(text)
    text = text.strip().lower()
    text = _SLUG_STRIP_RE.sub("", text)
    return text.replace(" ", "-")


def _extract_markdown_anchors(text: str) -> set[str]:
    anchors: set[str] = set()
    slug_counts: dict[str, int] = {}

    def record_heading(raw_heading: str) -> None:
        base = _github_slug(raw_heading)
        if not base:
            return
        count = slug_counts.get(base, 0)
        if count == 0 and base not in anchors:
            anchors.add(base)
            slug_counts[base] = 1
            return
        suffix = max(count, 1)
        candidate = f"{base}-{suffix}"
        while candidate in anchors:
            suffix += 1
            candidate = f"{base}-{suffix}"
        anchors.add(candidate)
        slug_counts[base] = suffix + 1

    prev_line_no = -2
    prev_line = ""
    for line_no, line in _iter_non_fenced_lines(text):
        masked = _mask_inline_code(line)
        for id_match in _HTML_ID_RE.finditer(masked):
            raw_id = id_match.group(1) or id_match.group(2)
            if raw_id:
                anchors.add(raw_id)
                anchors.add(raw_id.lower())

        atx = _ATX_HEADING_RE.match(line)
        if atx is not None:
            record_heading(atx.group(1))
            prev_line_no = -2
            prev_line = ""
            continue

        if (
            line_no == prev_line_no + 1
            and prev_line.strip()
            and not prev_line.lstrip().startswith((">", "-", "*", "+", "|"))
            and _SETEXT_UNDERLINE_RE.match(line) is not None
        ):
            record_heading(prev_line.strip())
            prev_line_no = -2
            prev_line = ""
            continue

        prev_line_no = line_no
        prev_line = line

    return anchors


def _validate_link_target(
    ctx: RepoContext,
    rel: str,
    line_no: int,
    raw_target: str,
    get_anchors: Callable[[Path], set[str]],
) -> Finding | None:
    file_path = ctx.root / rel
    target = raw_target.strip()
    if not target or target.startswith("//") or _URI_SCHEME_RE.match(target):
        return None
    raw_path, has_frag, raw_frag = target.partition("#")
    unquoted_path = unquote(raw_path.split("?", 1)[0])
    try:
        if unquoted_path == "":
            resolved_target = file_path.resolve()
        elif unquoted_path.startswith("/"):
            resolved_target = (ctx.root / unquoted_path.lstrip("/")).resolve()
        else:
            resolved_target = (file_path.parent / unquoted_path).resolve()
    except (OSError, RuntimeError, ValueError):
        return Finding(
            check="links",
            rule="DOCS-R02",
            severity="error",
            path=rel,
            line=line_no,
            message=f"broken local link target '{target}'",
        )
    if not resolved_target.is_relative_to(ctx.root):
        return Finding(
            check="links",
            rule="DOCS-R02",
            severity="error",
            path=rel,
            line=line_no,
            message=f"local link target escapes repository root '{target}'",
        )
    if not resolved_target.exists():
        return Finding(
            check="links",
            rule="DOCS-R02",
            severity="error",
            path=rel,
            line=line_no,
            message=f"broken local link target '{target}'",
        )
    if (
        has_frag
        and raw_frag
        and resolved_target.is_file()
        and resolved_target.suffix.lower() == ".md"
    ):
        frag = unquote(raw_frag)
        anchors = get_anchors(resolved_target)
        if frag not in anchors and frag.lower() not in anchors:
            return Finding(
                check="links",
                rule="DOCS-R02",
                severity="error",
                path=rel,
                line=line_no,
                message=f"missing heading/anchor '#{raw_frag}' in link target '{target}'",
            )
    return None


def check_links(ctx: RepoContext, options: CheckOptions) -> CheckResult:
    del options
    md_files = [rel for rel in ctx.files if rel.lower().endswith(".md")]
    if not md_files:
        return CheckResult(
            check="links", status="skipped", files_scanned=0, findings=()
        )

    findings: list[Finding] = []
    anchor_cache: dict[Path, set[str]] = {}

    def get_anchors(md_path: Path) -> set[str]:
        cached = anchor_cache.get(md_path)
        if cached is not None:
            return cached
        content = _read_text(md_path)
        extracted = _extract_markdown_anchors(content) if content is not None else set()
        anchor_cache[md_path] = extracted
        return extracted

    for rel in md_files:
        content = _read_text(ctx.root / rel)
        if content is None:
            continue
        for line_no, line in _iter_non_fenced_lines(content):
            ref_target = _parse_reference_definition(line)
            targets = (
                [ref_target] if ref_target is not None else _extract_inline_links(line)
            )
            for raw_target in targets:
                finding = _validate_link_target(
                    ctx, rel, line_no, raw_target, get_anchors
                )
                if finding is not None:
                    findings.append(finding)

    return _finalize_result("links", len(md_files), findings)
