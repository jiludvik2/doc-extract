"""Smoke tests for the doc-extract bootstrap package."""

from __future__ import annotations

import pytest

import doc_extract
from doc_extract.cli import main


def test_package_version() -> None:
    assert doc_extract.__version__ == "0.0.1"


def test_cli_version_flag(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc_info:
        main(["--version"])
    assert exc_info.value.code == 0
    assert "doc-extract 0.0.1" in capsys.readouterr().out


def test_cli_default_returns_zero(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == 0
    assert "doc-extract" in capsys.readouterr().out
