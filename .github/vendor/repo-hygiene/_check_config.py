"""Repository tool configuration, lockfile tracking, and suppression checks."""

from __future__ import annotations

import json
from pathlib import Path, PurePosixPath

from _diff_guard import (
    JS_TS_SUFFIXES,
    as_dict as _as_dict,
    as_str_list as _as_str_list,
    iter_js_comment_suppressions as _iter_js_comment_suppressions,
    iter_py_comment_suppressions as _iter_py_comment_suppressions,
    mypy_plugins as _mypy_plugins,
    parse_toml,
    ruff_mccabe_max_complexity as _ruff_mccabe_max_complexity,
    ruff_rule_matches as _ruff_rule_matches,
    ruff_rule_sets as _ruff_rule_sets,
)
from _hygiene_model import (
    _PYDANTIC_DEP_RE,
    REQUIRED_RUFF_RULES,
    CheckOptions,
    CheckResult,
    Finding,
    RepoContext,
    _finalize_result,
    _is_excluded_path,
    _read_text,
    _resolve_in_repo,
    strip_jsonc,
)


def _pyproject_declares_pydantic(data: dict[str, object]) -> bool:
    candidates: list[str] = []
    project = _as_dict(data.get("project"))
    if project is not None:
        candidates.extend(_as_str_list(project.get("dependencies")))
        opt_deps = _as_dict(project.get("optional-dependencies"))
        if opt_deps is not None:
            for group_deps in opt_deps.values():
                candidates.extend(_as_str_list(group_deps))
    dep_groups = _as_dict(data.get("dependency-groups"))
    if dep_groups is not None:
        for group_deps in dep_groups.values():
            candidates.extend(_as_str_list(group_deps))
    return any(_PYDANTIC_DEP_RE.match(dep.strip()) is not None for dep in candidates)


def _check_ruff_config(rel: str, tool: dict[str, object] | None) -> list[Finding]:
    ruff = _as_dict(tool.get("ruff")) if tool is not None else None
    if ruff is None:
        return [
            Finding(
                check="config",
                rule="PY-R04",
                severity="warning",
                path=rel,
                line=None,
                message=(
                    "pyproject.toml missing [tool.ruff.lint] configuration for required rules: "
                    + ", ".join(REQUIRED_RUFF_RULES)
                ),
            )
        ]
    findings: list[Finding] = []
    selected, ignored = _ruff_rule_sets(ruff)
    missing = [
        required
        for required in REQUIRED_RUFF_RULES
        if not any(_ruff_rule_matches(rule, required) for rule in selected)
        or any(_ruff_rule_matches(rule, required) for rule in ignored)
    ]
    if missing:
        findings.append(
            Finding(
                check="config",
                rule="PY-R04",
                severity="warning",
                path=rel,
                line=None,
                message=f"[tool.ruff.lint] missing required rules: {', '.join(missing)}",
            )
        )
    max_complexity = _ruff_mccabe_max_complexity(ruff)
    if max_complexity is None or max_complexity > 15:
        findings.append(
            Finding(
                check="config",
                rule="PY-R04",
                severity="warning",
                path=rel,
                line=None,
                message="[tool.ruff.lint.mccabe] missing max-complexity <= 15",
            )
        )
    return findings


def _check_mypy_config(
    rel: str,
    data: dict[str, object],
    tool: dict[str, object] | None,
) -> list[Finding]:
    mypy_cfg = _as_dict(tool.get("mypy")) if tool is not None else None
    findings: list[Finding] = []
    if mypy_cfg is None:
        findings.append(
            Finding(
                check="config",
                rule="PY-R05",
                severity="warning",
                path=rel,
                line=None,
                message="pyproject.toml missing [tool.mypy] with strict = true",
            )
        )
    elif mypy_cfg.get("strict") is not True:
        findings.append(
            Finding(
                check="config",
                rule="PY-R05",
                severity="warning",
                path=rel,
                line=None,
                message="[tool.mypy] does not set strict = true",
            )
        )
    if _pyproject_declares_pydantic(data) and (
        mypy_cfg is None or "pydantic.mypy" not in _mypy_plugins(mypy_cfg)
    ):
        findings.append(
            Finding(
                check="config",
                rule="PY-R06",
                severity="warning",
                path=rel,
                line=None,
                message='pydantic dependency declared without "pydantic.mypy" in [tool.mypy].plugins',
            )
        )
    return findings


def _check_pyproject(rel: str, text: str) -> list[Finding]:
    try:
        data = parse_toml(text)
    except (ValueError, RecursionError) as error:
        return [
            Finding(
                check="config",
                rule="PY-R04",
                severity="warning",
                path=rel,
                line=None,
                message=f"could not parse pyproject.toml: {error}",
            )
        ]
    tool = _as_dict(data.get("tool"))
    return [*_check_ruff_config(rel, tool), *_check_mypy_config(rel, data, tool)]


def _tsconfig_parent_candidates(base_dir: Path, parent_ref: str) -> list[Path]:
    raw_candidate = base_dir / parent_ref
    candidates = [raw_candidate]
    if raw_candidate.name and raw_candidate.suffix != ".json":
        candidates.append(raw_candidate.with_name(f"{raw_candidate.name}.json"))
    return candidates


def _resolve_tsconfig_extends(
    root: Path,
    resolved: Path,
    extends_val: object,
    exclude_globs: tuple[str, ...],
) -> list[Path]:
    if isinstance(extends_val, str):
        extends_list = [extends_val]
    elif isinstance(extends_val, list):
        extends_list = [item for item in extends_val if isinstance(item, str)]
    else:
        return []
    targets: list[Path] = []
    for parent_ref in reversed(extends_list):
        if not parent_ref.startswith((".", "/")):
            continue
        for candidate in _tsconfig_parent_candidates(resolved.parent, parent_ref):
            try:
                cand_resolved = candidate.resolve()
            except (OSError, RuntimeError, ValueError):
                continue
            if (
                cand_resolved.is_relative_to(root)
                and not _is_excluded_path(
                    cand_resolved.relative_to(root).as_posix(), exclude_globs
                )
                and cand_resolved.is_file()
            ):
                targets.append(cand_resolved)
                break
    return targets


def _read_tsconfig_dict(
    root: Path,
    path: Path,
    seen: set[Path],
    exclude_globs: tuple[str, ...],
) -> tuple[Path, dict[str, object]] | None:
    try:
        resolved = path.resolve()
    except (OSError, RuntimeError, ValueError):
        return None
    if (
        not resolved.is_relative_to(root)
        or _is_excluded_path(resolved.relative_to(root).as_posix(), exclude_globs)
        or resolved in seen
    ):
        return None
    seen.add(resolved)
    text = _read_text(resolved)
    if text is None:
        return None
    try:
        data = _as_dict(json.loads(strip_jsonc(text)))
    except (ValueError, RecursionError):
        return None
    return (resolved, data) if data is not None else None


def _load_tsconfig_bool_option(
    root: Path,
    path: Path,
    option: str,
    seen: set[Path],
    exclude_globs: tuple[str, ...] = (),
) -> bool | None:
    loaded = _read_tsconfig_dict(root, path, seen, exclude_globs)
    if loaded is None:
        return None
    resolved, data = loaded
    compiler_options = _as_dict(data.get("compilerOptions"))
    if compiler_options is not None and option in compiler_options:
        return compiler_options.get(option) is True
    for cand_resolved in _resolve_tsconfig_extends(
        root, resolved, data.get("extends"), exclude_globs
    ):
        inherited = _load_tsconfig_bool_option(
            root, cand_resolved, option, seen, exclude_globs
        )
        if inherited is not None:
            return inherited
    return None


def _resolve_tsconfig_reference(
    root: Path,
    base_dir: Path,
    ref_item: object,
    seen: set[Path],
    exclude_globs: tuple[str, ...],
) -> str | None:
    ref_dict = _as_dict(ref_item)
    ref_path_str = ref_dict.get("path") if ref_dict is not None else None
    if not isinstance(ref_path_str, str) or not ref_path_str:
        return None
    try:
        ref_target = (base_dir / ref_path_str).resolve()
        if ref_target.is_dir():
            ref_target = (ref_target / "tsconfig.json").resolve()
    except (OSError, RuntimeError, ValueError):
        return None
    if (
        ref_target in seen
        or not ref_target.is_relative_to(root)
        or not ref_target.is_file()
    ):
        return None
    ref_rel = ref_target.relative_to(root).as_posix()
    return None if _is_excluded_path(ref_rel, exclude_globs) else ref_rel


def _check_tsconfig(
    root: Path,
    rel: str,
    text: str,
    seen: set[Path],
    exclude_globs: tuple[str, ...],
) -> list[Finding]:
    resolved = (root / rel).resolve()
    if resolved in seen:
        return []
    seen.add(resolved)
    try:
        loaded = json.loads(strip_jsonc(text))
    except (ValueError, RecursionError) as error:
        return [
            Finding(
                check="config",
                rule="REACT-R02",
                severity="warning",
                path=rel,
                line=None,
                message=f"could not parse tsconfig.json: {error}",
            )
        ]
    data = _as_dict(loaded)
    if data is None:
        return []
    files = data.get("files")
    references = data.get("references")
    if (
        isinstance(files, list)
        and len(files) == 0
        and isinstance(references, list)
        and references
    ):
        ref_findings: list[Finding] = []
        base_dir = (root / rel).parent
        for ref_item in references:
            ref_rel = _resolve_tsconfig_reference(
                root, base_dir, ref_item, seen, exclude_globs
            )
            ref_text = _read_text(root / ref_rel) if ref_rel is not None else None
            if ref_rel is not None and ref_text is not None:
                ref_findings.extend(
                    _check_tsconfig(root, ref_rel, ref_text, seen, exclude_globs)
                )
        return ref_findings
    findings: list[Finding] = []
    file_name = PurePosixPath(rel).name
    findings.extend(
        Finding(
            check="config",
            rule="REACT-R02",
            severity="warning",
            path=rel,
            line=None,
            message=f"{file_name} compilerOptions.{option} is not true",
        )
        for option in ("strict", "noUncheckedIndexedAccess")
        if _load_tsconfig_bool_option(root, root / rel, option, set(), exclude_globs)
        is not True
    )
    return findings


def _check_python_suppressions(rel: str, text: str) -> list[Finding]:
    return [
        Finding(
            check="config",
            rule=rule,
            severity=severity,
            path=rel,
            line=line_no,
            message=message,
        )
        for line_no, rule, severity, message in _iter_py_comment_suppressions(
            text, include_coded=False
        )
    ]


def _check_js_suppressions(rel: str, text: str) -> list[Finding]:
    return [
        Finding(
            check="config",
            rule=rule,
            severity=severity,
            path=rel,
            line=line_no,
            message=message,
        )
        for line_no, rule, severity, message in _iter_js_comment_suppressions(
            text, include_coded=False
        )
    ]


_LOCKFILES_BY_MANIFEST: dict[str, tuple[str, ...]] = {
    "pyproject.toml": ("uv.lock",),
    "package.json": ("package-lock.json", "pnpm-lock.yaml", "yarn.lock"),
}


def _untracked_lockfile_findings(
    ctx: RepoContext,
    tracked_set: set[str],
    posix: PurePosixPath,
    manifest_name: str,
    exclude_globs: tuple[str, ...],
) -> list[Finding]:
    found: list[Finding] = []
    for lock_name in _LOCKFILES_BY_MANIFEST[manifest_name]:
        lock_rel = str(posix.with_name(lock_name))
        if (
            lock_rel not in tracked_set
            and not _is_excluded_path(lock_rel, exclude_globs)
            and _resolve_in_repo(ctx.root, ctx.root / lock_rel, exclude_globs)
            is not None
        ):
            found.append(
                Finding(
                    check="config",
                    rule="SETUP-R02",
                    severity="error",
                    path=lock_rel,
                    line=None,
                    message=f"{lock_name} exists alongside tracked {manifest_name} but is untracked in git",
                )
            )
    return found


def _inspect_config_entry(
    ctx: RepoContext,
    rel: str,
    tracked_set: set[str],
    seen_tsconfigs: set[Path],
    exclude_globs: tuple[str, ...],
) -> tuple[bool, list[Finding]]:
    posix = PurePosixPath(rel)
    name = posix.name
    suffix = posix.suffix.lower()
    if name not in {
        "pyproject.toml",
        "package.json",
        "tsconfig.json",
    } and suffix not in {
        ".py",
        *JS_TS_SUFFIXES,
    }:
        return False, []
    found: list[Finding] = []
    is_git_repo = (ctx.root / ".git").exists()
    if is_git_repo and name in _LOCKFILES_BY_MANIFEST:
        found.extend(
            _untracked_lockfile_findings(ctx, tracked_set, posix, name, exclude_globs)
        )
    content = _read_text(ctx.root / rel)
    if content is None or name == "package.json":
        return True, found
    if name == "pyproject.toml":
        found.extend(_check_pyproject(rel, content))
    elif name == "tsconfig.json":
        found.extend(
            _check_tsconfig(ctx.root, rel, content, seen_tsconfigs, exclude_globs)
        )
    elif suffix == ".py":
        found.extend(_check_python_suppressions(rel, content))
    else:
        found.extend(_check_js_suppressions(rel, content))
    return True, found


def check_config(ctx: RepoContext, options: CheckOptions) -> CheckResult:
    findings: list[Finding] = []
    files_scanned = 0
    tracked_set = set(ctx.files)
    seen_tsconfigs: set[Path] = set()
    for rel in ctx.files:
        scanned, entry_findings = _inspect_config_entry(
            ctx, rel, tracked_set, seen_tsconfigs, options.exclude_globs
        )
        if scanned:
            files_scanned += 1
            findings.extend(entry_findings)
    return _finalize_result("config", files_scanned, findings)
