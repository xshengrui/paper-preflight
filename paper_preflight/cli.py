"""A deterministic dispatcher. Only the citation registry can use a network."""

from __future__ import annotations

import argparse
import csv
import math
import os
import struct
import sys
from pathlib import Path
from typing import Iterator, NoReturn, Sequence
from xml.etree.ElementTree import ParseError

from . import __version__, blind, figs, tables
from .cite import cli as cite
from .cite.inputs import parse
from .common import Parser, Report, save, validate_outputs

INPUT_ERRORS = (
    OSError,
    ValueError,
    TypeError,
    RuntimeError,
    OverflowError,
    ParseError,
    struct.error,
    csv.Error,
    LookupError,
)

RASTER = {".png", ".jpg", ".jpeg", ".svg", ".pdf"}
SOURCES = {
    ".tex",
    ".bib",
    ".md",
    ".rst",
    ".txt",
    ".toml",
    ".yaml",
    ".yml",
    ".cfg",
}
IGNORE = {
    ".git",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    "dist",
    "build",
    ".tox",
}


def modules(path: Path, single: bool) -> Iterator[str]:
    ext = path.suffix.lower()
    if (
        ext in SOURCES
        or (single and ext in {".sty", ".cls", ".bst"})
        or ext == ".pdf"
        or path.name.lower()
        in ("setup.py", "readme", "makefile", "license", "citation.cff")
    ):
        yield "blind"
    if ext in RASTER:
        yield "figs"
    if ext == ".tex":
        yield "tables"
    if ext == ".bib" or (single and ext in {".txt", ".tsv"}):
        yield "cite"


def walk(path: Path) -> Iterator[Path]:
    def fail(error: OSError) -> NoReturn:
        raise error

    if path.name == ".env" or path.name.startswith(".env."):
        raise ValueError("Environment files are outside the supported inputs")
    if path.is_file():
        yield path
    elif path.is_dir():
        for folder, dirs, files in os.walk(path, onerror=fail):
            dirs[:] = sorted(
                d for d in dirs if d not in IGNORE and not d.startswith(".")
            )
            for name in sorted(files):
                item = Path(folder) / name
                if (
                    not name.startswith(".")
                    and not item.is_symlink()
                    and item.is_file()
                ):
                    yield item
    else:
        raise ValueError("Target is not a regular file or directory")


def positive(value: str) -> float:
    x = float(value)
    if not math.isfinite(x) or x <= 0:
        raise argparse.ArgumentTypeError("Expected a finite positive number")
    return x


def flags(command: str, argv: Sequence[str]) -> tuple[Parser, argparse.Namespace]:
    parser = Parser(prog="paper-preflight " + command, allow_abbrev=False)
    parser.private = "--summary-only" in argv
    parser.add_argument("target", type=Path)
    parser.add_argument("--format", choices=["text", "json", "md"], default="text")
    parser.add_argument("--out", type=Path)
    parser.add_argument(
        "-q",
        "--quiet",
        action="store_true",
        help="Print only a single line of counts, preserving the selected report on disk",
    )
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--strict", action="store_true", help="Exit 1 on any FAIL")
    parser.add_argument(
        "--summary-only",
        action="store_true",
        help="Only counts and rule codes, including saved output",
    )
    if command in ("blind", "check"):
        parser.add_argument("--deny-name", action="append", default=[])
        parser.add_argument("--deny-handle", action="append", default=[])
        parser.add_argument(
            "--allowlist", type=Path, help="One exact public URL per line"
        )
    if command in ("tables", "check"):
        for option in ("--higher-is-better", "--lower-is-better"):
            parser.add_argument(
                option,
                action="append",
                default=[],
                metavar="COLUMN",
                help="Header, 1-based column or '*' (repeatable)",
            )
    if command in ("figs", "check"):
        parser.add_argument("--column-width-in", type=positive, default=3.3)
        parser.add_argument("--min-dpi", type=positive, default=300)
    if command == "check":
        cite.options(parser)
    return parser, parser.parse_args(argv)


def execute(command: str, args: argparse.Namespace) -> int:
    path = args.target
    single = path.is_file()
    inputs = []
    for field in ("allowlist", "offline_fixture"):
        extra = getattr(args, field, None)
        if extra:
            inputs.append(extra)
    if hasattr(args, "allowlist"):
        args.allowed = set()
        if args.allowlist:
            args.allowed = {
                s.strip().rstrip("/")
                for s in cite.read_input(args.allowlist).splitlines()
                if s.strip()
            }
        args.deny_handle = {h.strip().lstrip("@~").casefold() for h in args.deny_handle}
        if any(not x.strip() for x in list(args.deny_handle) + args.deny_name):
            raise ValueError("Empty denial selector")
    if hasattr(args, "higher_is_better"):
        args.higher_is_better = {x.casefold() for x in args.higher_is_better}
        args.lower_is_better = {x.casefold() for x in args.lower_is_better}
        if args.lower_is_better & args.higher_is_better:
            raise ValueError("Conflicting direction flags")
    jobs = []
    for item in walk(path):
        if not single and item in inputs:
            continue
        tasks = [name for name in modules(item, single) if command in ("check", name)]
        if tasks:
            jobs.append((item, tasks))
    if not jobs:
        raise ValueError("No applicable files")
    if args.out:
        inputs.append(path)
        if not single:
            inputs.extend(item for item, _ in jobs)
        validate_outputs([args.out], inputs, args.force)
    emit = Report()
    client = cite.registry(args) if command == "check" else None
    pending = []
    try:
        for item, tasks in jobs:
            emit.path = item.name if single else item.relative_to(path).as_posix()
            ext = item.suffix.lower()
            name = "file read"
            try:
                data = item.read_bytes() if ext in RASTER else cite.read_input(item)
                if not data.strip():
                    raise ValueError("Empty input")
                history = None
                for name in tasks:
                    if name == "blind":
                        history = blind.run(data, ext, emit, args)
                    elif name == "tables":
                        assert isinstance(data, str)
                        tables.run(data, emit, args)
                    elif name == "figs":
                        assert isinstance(data, bytes)
                        figs.run(data, ext, emit, args, history)
                    else:
                        assert isinstance(data, str)
                        pending.append(
                            (
                                emit.path,
                                parse(data, "bib" if ext == ".bib" else "auto"),
                            )
                        )
            except INPUT_ERRORS as error:
                if single:
                    raise
                emit("SKIP", "INPUT.FILE", f"Cannot complete {name}: {error}")
        # Validate every input before making even an opt-in request.
        for emit.path, rows in pending:
            assert client is not None
            for i, row in enumerate(cite.make_report(rows, client)["results"], 1):
                state = row["status"]
                level = {
                    "review": "PASS",
                    "invalid": "FAIL",
                    "mismatch": "FAIL",
                    "ambiguous": "WARN",
                    "unverified": "SKIP",
                }[state]
                emit(
                    level,
                    "CITE." + state.upper(),
                    f"Reference {i}. "
                    + (cite.describe(row) or "Check original evidence"),
                )
    finally:
        if client:
            client.close()
    result = emit.render(args.format, args.summary_only)
    if args.out:
        save(args.out, result, args.force, inputs)
    print(emit.brief() if args.quiet else result, end="")
    return int(args.strict and any(x["status"] == "FAIL" for x in emit.items))


def main(argv: Sequence[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    parser = Parser(
        prog="paper-preflight",
        allow_abbrev=False,
        description="Offline manuscript checks. Use COMMAND --help for options.",
    )
    parser.private = "--summary-only" in argv
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("command", choices=["check", "cite", "blind", "tables", "figs"])
    command = parser.parse_args(argv[:1]).command
    if command == "cite":
        return cite.main(argv[1:])
    parser, args = flags(command, argv[1:])
    try:
        return execute(command, args)
    except INPUT_ERRORS as error:
        parser.error(str(error))
