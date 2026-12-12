"""CLI entry point for doc-extract."""

from __future__ import annotations

import argparse
from collections.abc import Sequence

from doc_extract import __version__


def build_parser() -> argparse.ArgumentParser:
    """Build the top-level doc-extract CLI argument parser."""
    parser = argparse.ArgumentParser(
        prog="doc-extract",
        description="Hardened, deterministic document extraction library and CLI.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the doc-extract CLI entry point."""
    parser = build_parser()
    parser.parse_args(argv)
    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
