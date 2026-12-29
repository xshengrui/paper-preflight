"""Serialize the same decisions for humans, agents and pipelines."""

from __future__ import annotations

import csv
import html
import json
import math
import os
import re
import sys
from argparse import Namespace
from pathlib import Path
from typing import Any, Sequence
from urllib.parse import quote

from .. import __version__
from ..common import Parser, count_table, finding_table, save, validate_outputs
from .check import check
from .inputs import parse
from .sources import Registry

LABELS = {
    "invalid": ("31", "✗ 标识异常"),
    "mismatch": ("33", "⚠ 字段冲突"),
    "ambiguous": ("35", "？ 候选待确认"),
    "review": ("36", "☐ 回原表"),
    "unverified": ("90", "… 未核完"),
}
TASKS = [
    "原文页码或表号 / page or table",
    "分子与分母 / numerator and denominator",
    "对象、版本、条件 / population, version and conditions",
    "原句支持范围 / claim scope",
]


def printable(value: object) -> str:
    return re.sub(r"[\x00-\x1f\x7f-\x9f]", " ", str(value))


def escape(value: object) -> str:
    return re.sub(r"([\\`*_{}\[\]()|!#])", r"\\\1", html.escape(printable(value)))


def describe(r: dict[str, Any]) -> str:
    notes = [r["note"]] if r["note"] else []
    for k, (a, b) in r["conflicts"].items():
        notes.append(f"{k} {a} → {b}")
    if r["missing"]:
        notes.append("missing " + ", ".join(r["missing"]))
    for k, v in r["matches"].items():
        if k == "journal" or v not in ("exact", "normalized"):
            notes.append(f"{k}={v}")
    if "total_candidates" in r:
        notes.append(f"{len(r['candidates'])}/{r['total_candidates']} candidates")
    return " · ".join(notes)


def candidate_text(c: dict[str, Any]) -> str:
    return f"{c['title']} — {c['author']} ({c['year']}) {c['journal']} · {c['url']} · {c['similarity']:.4f}"


def reference(r: dict[str, Any]) -> str:
    row = r["input"]
    return str(row["doi"] or row["arxiv"] or row["title"] or row["label"])


def make_report(rows: list[dict[str, Any]], client: Registry) -> dict[str, Any]:
    results = [check(row, client) for row in rows]
    tasks = []
    for i, r in enumerate(results, 1):
        if r["status"] == "review":
            item = r["input"]
            tasks.append(
                {
                    "number": i,
                    "key": item["label"],
                    "doi": item["doi"],
                    "arxiv": item["arxiv"],
                    "title": item["title"],
                    "url": r["registered"]["url"],
                    "verify": TASKS,
                }
            )
    counts = {k: sum(r["status"] == k for r in results) for k in LABELS}
    return {
        "schema": 2,
        "mode": "live" if client.fixture is None else "offline",
        "title_lookup": client.title_lookup,
        "counts": counts,
        "lookups": len(client.cache),
        "results": results,
        "checklist": tasks,
    }


def read_input(name: Path | str) -> str:
    if Path(name).name == ".env" or Path(name).name.startswith(".env."):
        raise ValueError("Environment files are unsupported")
    if name == "-":
        raw = getattr(sys.stdin, "buffer", sys.stdin).read()
    else:
        raw = Path(name).read_bytes()
    try:
        text = raw.decode("utf-8") if isinstance(raw, bytes) else raw
        if re.search(r"[\x00-\x08\x0b\x0e-\x1f\ud800-\udfff\ufffd]", text):
            raise ValueError
        return text
    except ValueError:
        raise ValueError("Invalid UTF-8 text. 输入须为有效的 UTF-8 文本。") from None


def terminal(report: dict[str, Any], color: bool) -> None:
    print(
        f"Cite Guard · {report['mode']}  |  {len(report['results'])} rows  |  {report['lookups']} lookups"
    )
    for i, r in enumerate(report["results"], 1):
        code, label = LABELS[r["status"]]
        if color:
            label = f"\033[{code}m{label}\033[0m"
        print(
            f"{i:02} {label} {r['status']} {r['source'] or '—'}  "
            + printable(f"[{r['input']['label']}] {reference(r)}")
        )
        if describe(r):
            print("   " + printable(describe(r)))
        if r["status"] == "ambiguous":
            for c in r["candidates"]:
                print("   • " + printable(candidate_text(c)))
        if r["status"] == "review":
            print("   " + printable(r["registered"]["url"]))
    print("  ".join(f"{k} {v}" for k, v in report["counts"].items()))
    print("Crossref 404 ≠ 文献不存在。书目过关仍须回原表核对分母、条件和结论。")


def markdown(report: dict[str, Any], unified: bool = False) -> str:
    lines = [
        "# Research Cite Guard · " + report["mode"],
        "",
        "Crossref 404 ≠ 文献不存在。元数据一致仍须核对原文。",
        "",
    ]
    if unified:
        items = []
        for i, r in enumerate(report["results"], 1):
            source = f"{r['source']} {reference(r)}".strip()
            details = [source, f"HTTP {r['http']}" if r["http"] else "", describe(r)]
            items.append(
                dict(
                    status=r["status"],
                    rule="CITE." + r["status"].upper(),
                    file=f"Reference {i} [{r['input']['label']}]",
                    message=" · ".join(x for x in details if x),
                )
            )
        lines.append(finding_table(items).rstrip())
    else:
        # Preserve the historical -m evidence checklist and its pinned replay.
        lines.extend(
            [
                "| # | Key | Source / reference | HTTP | Result | Details (input → registry) |",
                "|---|---|---|---|---|---|",
            ]
        )
        for i, r in enumerate(report["results"], 1):
            fields = [
                i,
                r["input"]["label"],
                r["source"] + " " + reference(r),
                r["http"] or "—",
                r["status"],
                describe(r),
            ]
            lines.append("| " + " | ".join(map(escape, fields)) + " |")
    for i, r in enumerate(report["results"], 1):
        if r["status"] == "ambiguous":
            lines += ["", f"### {i}. Candidates", ""]
            lines.extend("- " + escape(candidate_text(c)) for c in r["candidates"])
    lines += ["", "## 人工核表清单 / Evidence checklist", ""]
    for task in report["checklist"]:
        text = task["doi"] or task["arxiv"] or "Source record"
        url = quote(task["url"], safe=":/%")
        lines += [
            f"### {task['number']}. {escape(task['title'])}",
            "",
            f"[{escape(text)}]({url})",
            "",
        ]
        lines.extend("- [ ] " + s for s in task["verify"])
        lines.append("")
    return "\n".join(lines)


def options(parser: Parser) -> None:
    lookup = parser.add_mutually_exclusive_group()
    lookup.add_argument(
        "--enable-title-lookup",
        action="store_true",
        help="Include title + year in OpenAlex lookups (use public titles only)",
    )
    lookup.add_argument(
        "--no-title-lookup", dest="enable_title_lookup", action="store_false"
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--online",
        action="store_true",
        help="Allow registry requests for public references",
    )
    mode.add_argument("--offline-fixture", type=Path, metavar="FILE")
    parser.add_argument("--timeout", type=float, default=8)
    parser.add_argument("--mailto", default="")


def registry(args: Namespace) -> Registry:
    if not math.isfinite(args.timeout) or args.timeout <= 0:
        raise ValueError("timeout must be positive")
    if args.mailto and not re.fullmatch(
        r"[\w.+-]+@[\w.-]+\.[\w-]+", args.mailto, re.ASCII
    ):
        raise ValueError("invalid contact address")
    fixture: dict[str, Any] | None = None if args.online else {}
    if args.offline_fixture:
        fixture = json.loads(read_input(args.offline_fixture))
        if not isinstance(fixture, dict):
            raise ValueError("Expected fixture object")
    return Registry(args.mailto, args.timeout, fixture, args.enable_title_lookup)


def main(argv: Sequence[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    parser = Parser(
        prog="paper-preflight cite",
        allow_abbrev=False,
        description="Screen references. Offline unless --online. Use - for stdin.",
    )
    parser.private = "--summary-only" in argv
    parser.add_argument(
        "-q",
        "--quiet",
        action="store_true",
        help="Print one line of citation counts, preserving saved reports",
    )
    parser.add_argument("input", nargs="?", default="-")
    parser.add_argument(
        "--format",
        choices=["auto", "text", "bib", "tsv", "json", "md"],
        default="auto",
        help="Report format json/md or legacy text/bib/tsv input hint",
    )
    parser.add_argument(
        "--input-format", choices=["auto", "text", "bib", "tsv"], default="auto"
    )
    parser.add_argument("--version", action="version", version=__version__)
    options(parser)
    parser.add_argument("-m", "--markdown", type=Path)
    parser.add_argument("-j", "--json", type=Path)
    parser.add_argument("--out", type=Path, help="Write selected format (default JSON)")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--no-color", action="store_true")
    parser.add_argument(
        "--summary-only", action="store_true", help="Redact terminal and saved reports"
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Require review status for every reference",
    )
    args = parser.parse_args(argv)
    try:
        outputs = [x for x in (args.markdown, args.json, args.out) if x]
        inputs = [Path(args.input)] if args.input != "-" else []
        if args.offline_fixture:
            inputs.append(args.offline_fixture)
        validate_outputs(outputs, inputs, args.force)
        if args.format in ("bib", "text", "tsv") and args.input_format not in (
            "auto",
            args.format,
        ):
            raise ValueError("Conflicting --format and --input-format input hints")
        kind = (
            args.format if args.format in ("bib", "text", "tsv") else args.input_format
        )
        if kind == "auto" and args.input.lower().endswith(".bib"):
            kind = "bib"
        # Validate options before a potentially blocking read from stdin.
        client = registry(args)
        try:
            rows = parse(read_input(args.input), kind)
            report = make_report(rows, client)
        finally:
            client.close()
        counts = report["counts"]
        data = {"counts": counts} if args.summary_only else report
        brief = "  ".join(f"{k} {v}" for k, v in counts.items()) + "\n"
        js = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
        md = (
            count_table(counts)
            if args.summary_only
            else markdown(report, unified=args.format == "md")
        )
        for path in outputs:
            save(
                path,
                md
                if path == args.markdown or (path == args.out and args.format == "md")
                else js,
                args.force,
                inputs,
            )
        if args.quiet or (args.summary_only and args.format not in ("json", "md")):
            print(brief, end="")
        elif args.format in ("json", "md"):
            print(js if args.format == "json" else md, end="")
        else:
            terminal(
                report,
                sys.stdout.isatty()
                and not args.no_color
                and "NO_COLOR" not in os.environ,
            )
        return int(args.strict and counts["review"] != len(rows))
    except (
        ValueError,
        TypeError,
        OSError,
        csv.Error,
        OverflowError,
        RuntimeError,
        LookupError,
    ) as e:
        parser.error(str(e))
