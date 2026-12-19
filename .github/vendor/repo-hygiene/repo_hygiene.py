#!/usr/bin/env python3
"""Deterministic repository hygiene CLI (Python 3.11+ stdlib only)."""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Sequence
from pathlib import Path, PurePosixPath

_TOOL_DIR = Path(__file__).resolve().parent
if str(_TOOL_DIR) not in sys.path:
    sys.path.insert(0, str(_TOOL_DIR))

from _check_config import check_config  # noqa: E402
from _check_links import _iter_non_fenced_lines, check_links  # noqa: E402
from _diff_guard import (  # noqa: E402
    CI_MASK_FAILURE_RE as _CI_MASK_FAILURE_RE,
    WorkflowBlock,
    collect_shell_commands as _collect_shell_commands,
    iter_workflow_ci_blocks as _iter_workflow_ci_blocks,
    run_diff_guard,
)
from _hygiene_model import (  # noqa: E402
    _CI_GLOBAL_FLAG_RE,
    _CI_LOCKED_FLAG_RE,
    _CI_NPM_INSTALL_RE,
    _CI_OFFICIAL_VERSION_TAG_RE,
    _CI_SHA40_RE,
    _CI_USES_RE,
    _CI_UV_CMD_RE,
    _HARDCODED_HOME_RE,
    DEFAULT_MAX_AGENTS_BYTES,
    RETIRED_DELIVERY_PATTERNS,
    CheckId,
    CheckOptions,
    CheckResult,
    CheckSpec,
    CheckStatus,
    Finding,
    RepoContext,
    _finalize_result,
    _read_text,
    build_repo_context,
)

_SHELL_SEG_SPLIT_RE = re.compile(r"&&|\|\||[;|]")


def _inspect_shell_commands(
    rel: str,
    block: WorkflowBlock,
    *,
    has_uv_lock: bool,
    has_npm_lock: bool,
) -> list[Finding]:
    findings: list[Finding] = []
    for line_no, _line_nos, cmd in _collect_shell_commands(
        block.commands, folded=block.folded
    ):
        if _CI_MASK_FAILURE_RE.search(cmd) is not None:
            findings.append(
                Finding(
                    check="ci",
                    rule="VERIFY-R08",
                    severity="error",
                    path=rel,
                    line=line_no,
                    message="shell command masks failures with '|| true' or '|| :'",
                )
            )
        for segment in _SHELL_SEG_SPLIT_RE.split(cmd):
            seg = segment.strip()
            if not seg:
                continue
            if (
                has_uv_lock
                and _CI_UV_CMD_RE.search(seg) is not None
                and _CI_LOCKED_FLAG_RE.search(seg) is None
            ):
                findings.append(
                    Finding(
                        check="ci",
                        rule="SETUP-R05",
                        severity="warning",
                        path=rel,
                        line=line_no,
                        message="uv run/sync without --locked or --frozen in repository with tracked uv.lock",
                    )
                )
            if (
                has_npm_lock
                and _CI_NPM_INSTALL_RE.search(seg) is not None
                and _CI_GLOBAL_FLAG_RE.search(seg) is None
            ):
                findings.append(
                    Finding(
                        check="ci",
                        rule="SETUP-R05",
                        severity="warning",
                        path=rel,
                        line=line_no,
                        message="use 'npm ci' instead of 'npm install' when package-lock.json is tracked",
                    )
                )
    return findings


def _is_workflow_file(rel: str) -> bool:
    parts = PurePosixPath(rel).parts
    if len(parts) != 3 or parts[0] != ".github" or parts[1] != "workflows":
        return False
    return parts[2].lower().endswith((".yml", ".yaml"))


def _check_uses_pinning(rel: str, block: WorkflowBlock) -> list[Finding]:
    if not block.commands:
        return []
    uses_match = _CI_USES_RE.match(block.commands[0][1])
    if uses_match is None:
        return []
    target = uses_match.group(1)
    if target.startswith(("./", "../", "docker://")):
        return []
    action, sep, ref = target.partition("@")
    is_official_tagged = (
        action.lower().startswith("actions/")
        and _CI_OFFICIAL_VERSION_TAG_RE.match(ref) is not None
    )
    if sep and (_CI_SHA40_RE.match(ref) is not None or is_official_tagged):
        return []
    return [
        Finding(
            check="ci",
            rule="VERIFY-R07",
            severity="warning",
            path=rel,
            line=block.line_no,
            message=(
                f"action '{target}' is not pinned to a 40-character commit SHA"
                " (or version tag for official actions/*)"
            ),
        )
    ]


def check_ci(ctx: RepoContext, options: CheckOptions) -> CheckResult:
    del options
    workflows = [rel for rel in ctx.files if _is_workflow_file(rel)]
    if not workflows:
        return CheckResult(check="ci", status="skipped", files_scanned=0, findings=())

    has_uv_lock = any(PurePosixPath(rel).name == "uv.lock" for rel in ctx.files)
    has_npm_lock = any(
        PurePosixPath(rel).name == "package-lock.json" for rel in ctx.files
    )
    findings: list[Finding] = []

    for rel in workflows:
        content = _read_text(ctx.root / rel)
        if content is None:
            continue
        for block in _iter_workflow_ci_blocks(content):
            if block.kind == "continue-on-error":
                findings.append(
                    Finding(
                        check="ci",
                        rule="VERIFY-R08",
                        severity="warning",
                        path=rel,
                        line=block.line_no,
                        message="workflow step sets continue-on-error: true",
                    )
                )
            elif block.kind == "run":
                findings.extend(
                    _inspect_shell_commands(
                        rel, block, has_uv_lock=has_uv_lock, has_npm_lock=has_npm_lock
                    )
                )
            else:
                findings.extend(_check_uses_pinning(rel, block))

    return _finalize_result("ci", len(workflows), findings)


def check_agents(ctx: RepoContext, options: CheckOptions) -> CheckResult:
    agent_files = [
        rel
        for rel in ctx.files
        if PurePosixPath(rel).name in ("AGENTS.md", "CLAUDE.md")
    ]
    if not agent_files:
        return CheckResult(
            check="agents", status="skipped", files_scanned=0, findings=()
        )

    findings: list[Finding] = []
    for rel in agent_files:
        file_path = ctx.root / rel
        try:
            raw_bytes = file_path.read_bytes()
        except OSError:
            continue
        size = len(raw_bytes)
        if size > options.max_agents_bytes:
            findings.append(
                Finding(
                    check="agents",
                    rule="AGENT-R01",
                    severity="warning",
                    path=rel,
                    line=None,
                    message=(
                        f"file size {size} bytes exceeds max-agents-bytes limit "
                        f"({options.max_agents_bytes})"
                    ),
                )
            )
        text = raw_bytes.decode("utf-8", errors="replace")
        for line_no, line in _iter_non_fenced_lines(text):
            findings.extend(
                Finding(
                    check="agents",
                    rule="SETUP-R04",
                    severity="error",
                    path=rel,
                    line=line_no,
                    message=f"hardcoded user home path '{home_match.group(0)}'",
                )
                for home_match in _HARDCODED_HOME_RE.finditer(line)
            )
            findings.extend(
                Finding(
                    check="agents",
                    rule="AGENT-R01",
                    severity="warning",
                    path=rel,
                    line=line_no,
                    message=f"references retired delivery pattern '{pattern}'",
                )
                for pattern in RETIRED_DELIVERY_PATTERNS
                if pattern in line
            )

    return _finalize_result("agents", len(agent_files), findings)


def check_diff(ctx: RepoContext, options: CheckOptions) -> CheckResult:
    if options.diff_base is None:
        raise ValueError("--checks diff requires --diff <base-ref>")
    files_scanned, findings = run_diff_guard(
        ctx.root, options.diff_base, options.exclude_globs
    )
    return _finalize_result("diff", files_scanned, findings)


DEFAULT_CHECKS: tuple[CheckId, ...] = ("links", "config", "ci", "agents")
CHECK_ORDER: tuple[CheckId, ...] = ("links", "config", "ci", "agents", "diff")

_CHECK_ID_BY_NAME: dict[str, CheckId] = {
    "links": "links",
    "config": "config",
    "ci": "ci",
    "agents": "agents",
    "diff": "diff",
}

CHECK_REGISTRY: dict[CheckId, CheckSpec] = {
    "links": CheckSpec(
        check="links",
        description="Verify local Markdown links and heading/HTML anchors",
        run=check_links,
    ),
    "config": CheckSpec(
        check="config",
        description="Check lockfile tracking, ruff/mypy/tsconfig strictness, and bare suppressions",
        run=check_config,
    ),
    "ci": CheckSpec(
        check="ci",
        description="Check GitHub Actions workflows for pinning, error masking, and locked installs",
        run=check_ci,
    ),
    "agents": CheckSpec(
        check="agents",
        description="Check AGENTS.md/CLAUDE.md size, hardcoded home paths, and retired delivery references",
        run=check_agents,
    ),
    "diff": CheckSpec(
        check="diff",
        description="Check git diff against base ref for new suppressions, test skips, and weakened configs",
        run=check_diff,
    ),
}


def parse_checks_arg(raw: str) -> tuple[CheckId, ...]:
    tokens = [token.strip() for token in raw.split(",") if token.strip()]
    if not tokens:
        raise ValueError("at least one check must be specified")
    selected: list[CheckId] = []
    seen: set[CheckId] = set()
    for token in tokens:
        check_id = _CHECK_ID_BY_NAME.get(token)
        if check_id is None:
            valid = ",".join(CHECK_ORDER)
            raise ValueError(f"unknown check '{token}' (expected subset of {valid})")
        if check_id not in seen:
            seen.add(check_id)
            selected.append(check_id)
    return tuple(selected)


def run_checks(
    ctx: RepoContext,
    checks: Sequence[CheckId],
    options: CheckOptions,
) -> list[CheckResult]:
    return [CHECK_REGISTRY[check_id].run(ctx, options) for check_id in checks]


def _effective_status(result: CheckResult, *, strict: bool) -> CheckStatus:
    if (
        strict
        and result.status == "passed"
        and any(f.severity == "warning" for f in result.findings)
    ):
        return "failed"
    return result.status


def format_json_output(
    root: Path,
    results: Sequence[CheckResult],
    *,
    strict: bool,
) -> str:
    error_count = sum(
        1
        for result in results
        for finding in result.findings
        if finding.severity == "error"
    )
    warning_count = sum(
        1
        for result in results
        for finding in result.findings
        if finding.severity == "warning"
    )
    passed = error_count == 0 and (not strict or warning_count == 0)
    payload = {
        "root": str(root),
        "strict": strict,
        "passed": passed,
        "error_count": error_count,
        "warning_count": warning_count,
        "results": [
            {
                "check": result.check,
                "status": _effective_status(result, strict=strict),
                "files_scanned": result.files_scanned,
                "findings": [
                    {
                        "check": finding.check,
                        "rule": finding.rule,
                        "severity": finding.severity,
                        "path": finding.path,
                        "line": finding.line,
                        "message": finding.message,
                    }
                    for finding in result.findings
                ],
            }
            for result in results
        ],
    }
    return json.dumps(payload, indent=2)


def format_human_output(
    root: Path,
    results: Sequence[CheckResult],
    *,
    strict: bool,
) -> str:
    lines: list[str] = [f"repo-hygiene: {root}"]
    total_errors = 0
    total_warnings = 0
    all_findings: list[Finding] = []

    for result in results:
        errs = sum(1 for item in result.findings if item.severity == "error")
        warns = sum(1 for item in result.findings if item.severity == "warning")
        total_errors += errs
        total_warnings += warns
        all_findings.extend(result.findings)
        effective = _effective_status(result, strict=strict)
        label = {"passed": "PASS", "failed": "FAIL", "skipped": "SKIP"}[effective]
        file_word = "file" if result.files_scanned == 1 else "files"
        err_word = "error" if errs == 1 else "errors"
        warn_word = "warning" if warns == 1 else "warnings"
        if result.status == "skipped":
            lines.append(f"  {result.check:<7} {label:<4}  0 files")
        else:
            lines.append(
                f"  {result.check:<7} {label:<4}  {result.files_scanned:>4} {file_word:<5}  "
                f"({errs} {err_word}, {warns} {warn_word})"
            )

    if all_findings:
        lines.append("")
        for finding in all_findings:
            sev = "ERROR" if finding.severity == "error" else "WARN"
            loc = (
                f"{finding.path}:{finding.line}"
                if finding.line is not None
                else finding.path
            )
            lines.append(
                f"[{sev}] {finding.check}/{finding.rule} {loc}: {finding.message}"
            )

    passed = total_errors == 0 and (not strict or total_warnings == 0)
    verdict = "PASS" if passed else "FAIL"
    total_err_word = "error" if total_errors == 1 else "errors"
    total_warn_word = "warning" if total_warnings == 1 else "warnings"
    lines.append("")
    lines.append(
        f"Summary: {total_errors} {total_err_word}, {total_warnings} {total_warn_word} ({verdict})"
    )
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="repo-hygiene",
        description="Run deterministic repository hygiene checks.",
    )
    parser.add_argument(
        "path",
        nargs="?",
        default=".",
        help="Target repository directory (default: current directory).",
    )
    parser.add_argument(
        "--checks",
        default=None,
        help="Comma-separated checks to run (links,config,ci,agents,diff). Defaults to links,config,ci,agents, plus diff when --diff is given.",
    )
    parser.add_argument(
        "--diff",
        dest="diff_base",
        metavar="BASE_REF",
        default=None,
        help="Compare changes since merge-base(BASE_REF, HEAD) using the diff check.",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Treat warnings as failures (exit code 1).",
    )
    parser.add_argument(
        "--max-agents-bytes",
        type=int,
        default=DEFAULT_MAX_AGENTS_BYTES,
        help=f"Maximum byte size for AGENTS.md/CLAUDE.md (default: {DEFAULT_MAX_AGENTS_BYTES}).",
    )
    parser.add_argument(
        "--exclude",
        action="append",
        default=[],
        metavar="GLOB",
        help="Exclude paths matching GLOB (may be repeated).",
    )
    parser.add_argument(
        "--json",
        dest="as_json",
        action="store_true",
        help="Emit deterministic JSON output.",
    )
    return parser


def main(arguments: Sequence[str] | None = None) -> int:
    parser = build_parser()
    parsed = parser.parse_args(arguments)

    if parsed.max_agents_bytes < 0:
        print("ERROR: --max-agents-bytes must be non-negative", file=sys.stderr)
        return 2

    if parsed.checks is None:
        selected_checks = (
            (*DEFAULT_CHECKS, "diff")
            if parsed.diff_base is not None
            else DEFAULT_CHECKS
        )
    else:
        try:
            selected_checks = parse_checks_arg(parsed.checks)
        except ValueError as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 2

    if "diff" in selected_checks and parsed.diff_base is None:
        print("ERROR: --checks diff requires --diff <base-ref>", file=sys.stderr)
        return 2

    target = Path(parsed.path).expanduser()
    if not target.exists() or not target.is_dir():
        print(
            f"ERROR: path does not exist or is not a directory: {parsed.path}",
            file=sys.stderr,
        )
        return 2

    options = CheckOptions(
        max_agents_bytes=parsed.max_agents_bytes,
        exclude_globs=tuple(parsed.exclude),
        diff_base=parsed.diff_base,
    )
    ctx = build_repo_context(target, options.exclude_globs)
    try:
        results = run_checks(ctx, selected_checks, options)
    except ValueError as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2

    if parsed.as_json:
        print(format_json_output(ctx.root, results, strict=parsed.strict))
    else:
        print(format_human_output(ctx.root, results, strict=parsed.strict))

    error_count = sum(
        1
        for result in results
        for finding in result.findings
        if finding.severity == "error"
    )
    warning_count = sum(
        1
        for result in results
        for finding in result.findings
        if finding.severity == "warning"
    )
    passed = error_count == 0 and (not parsed.strict or warning_count == 0)
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
