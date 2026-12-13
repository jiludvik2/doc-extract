"""Typed security error primitives for ``doc_extract._security`` helpers."""

from __future__ import annotations

from typing import Literal, TypeAlias

SecurityErrorCode: TypeAlias = Literal[
    "unsafe_filesystem_path",
    "input_size_exceeded",
    "zip_bomb_or_budget_exceeded",
    "unsafe_archive_path",
    "unsafe_archive_symlink",
    "duplicate_case_entry",
    "locked_or_unsafe",
    "artifact_not_found",
    "sha256_mismatch",
    "corrupt_or_empty_archive",
    "forbidden_xml_doctype",
]


class SecurityError(Exception):
    """Typed violation raised by opt-in stateless security helpers."""

    def __init__(
        self,
        code: SecurityErrorCode,
        reason: str,
        *,
        detail: str | None = None,
    ) -> None:
        super().__init__(reason)
        self.code: SecurityErrorCode = code
        self.reason: str = reason
        self.detail: str | None = detail
