"""Stateless opt-in security helpers for ``doc-extract``.

This package initializer intentionally imports nothing so importing
``doc_extract._security.fs`` or ``doc_extract._security.zip`` never loads
third-party XML dependencies from ``doc_extract._security.xml``.
"""

from __future__ import annotations
