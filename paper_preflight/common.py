"""Shared input, report and privacy boundaries."""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import tempfile
import unicodedata
from collections import Counter
from pathlib import Path
from typing import Any, NoReturn, Sequence


class Parser(argparse.ArgumentParser):
    private = False

    def error(self, message: str) -> NoReturn:
        if self.private:
            self.exit(2, "ERROR INPUT_OR_ARGUMENTS\n")
        super().error(message)


def strip_comments(text: str) -> str:
    lines = []
    for line in text.splitlines():
        for i, c in enumerate(line):
            if c == "%" and (i - len(line[:i].rstrip("\\"))) % 2 == 0:
                line = line[:i]
                break
        lines.append(line)
    return "\n".join(lines)


def validate_outputs(
    paths: Sequence[Path], inputs: Sequence[Path], force: bool
) -> None:
    if not paths:
        return
    # Resolve aliases by filesystem identity, including differently cased names
    # and Unicode normalization on case-insensitive volumes.
    protected = {identity(src) for src in inputs}
    roots = {identity(src) for src in inputs if src.is_dir()}
    seen = set()
    for path in paths:
        # Check ancestry even for new reports. Resolve links before walking up
        # so that an external alias cannot hide an input directory.
        parent = path.parent.resolve()
        if roots and any(
            ancestor.is_dir() and identity(ancestor) in roots
            for ancestor in (parent, *parent.parents)
        ):
            raise ValueError("Choose a report path outside the scanned directory")
        if path.is_symlink() or not path.parent.is_dir():
            raise ValueError("Report requires a regular path in an existing directory")
        # Even a pair of new outputs may alias each other after the first write.
        key = (
            identity(path.parent),
            unicodedata.normalize("NFC", path.name).casefold(),
        )
        if key in seen:
            raise ValueError("Choose distinct output paths")
        seen.add(key)
        if not path.exists():
            continue
        if identity(path) in protected:
            raise ValueError("Cannot replace an input")
        if not force or not path.is_file() or path.stat().st_nlink > 1:
            raise ValueError(
                "Report exists. Choose another path or use --force on a regular file"
            )


def identity(path: Path) -> tuple[int, int]:
    stat = path.stat()
    return stat.st_dev, stat.st_ino


def save(path: Path, text: str, force: bool, inputs: Sequence[Path]) -> None:
    # Validation can precede long online lookups. Recheck at the write boundary.
    validate_outputs([path], inputs, force)
    if not force or not path.exists():
        with path.open("x", encoding="utf8") as f:
            f.write(text)
        return
    # Replace a directory entry atomically, never truncate an alias.
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
    try:
        tmp.write_text(text, encoding="utf8")
        validate_outputs([path], inputs, force)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


class Report:
    def __init__(self) -> None:
        self.items: list[dict[str, Any]] = []
        self.path = ""

    def __call__(
        self,
        level: str,
        rule: str,
        message: str,
        line: int | None = None,
        **metrics: object,
    ) -> None:
        item: dict[str, Any] = dict(
            status=level, rule=rule, file=self.path, message=message
        )
        if line:
            item["line"] = line
        self.items.append(dict(item, **metrics))

    def counts(self) -> dict[str, int]:
        counts = Counter(x["status"] for x in self.items)
        return {s: counts[s] for s in ("PASS", "FAIL", "WARN", "SKIP")}

    def brief(self) -> str:
        return "  ".join(f"{k} {v}" for k, v in self.counts().items()) + "\n"

    def render(self, fmt: str, private: bool) -> str:
        summary = self.counts()
        rules = dict(sorted(Counter(x["rule"] for x in self.items).items()))
        if fmt == "json":
            data: dict[str, Any] = dict(counts=summary, rules=rules)
            if not private:
                data["findings"] = self.items
            return json.dumps(data, indent=2, ensure_ascii=False) + "\n"
        if fmt == "md":
            if private:
                return count_table(summary) + "\n" + count_table(rules, "Rule")
            return finding_table(self.items)
        lines = [self.brief().rstrip(), ""]
        if private:
            lines.extend(f"{k} {v}" for k, v in rules.items())
        else:
            for item in self.items:
                lines.append(
                    f"{item['status']} {item['rule']} {location(item)} — {item['message']}"
                )
        return "\n".join(map(plain, lines)) + "\n"


def location(item: dict[str, Any]) -> str:
    return str(item["file"]) + (f":{item['line']}" if "line" in item else "")


def plain(value: str) -> str:
    return re.sub(r"[\x00-\x1f\x7f-\x9f]", " ", value)


def count_table(counts: dict[str, int], label: str = "Status") -> str:
    return f"| {label} | Count |\n| --- | ---: |\n" + "".join(
        f"| {key} | {value} |\n" for key, value in counts.items()
    )


def finding_table(items: list[dict[str, Any]]) -> str:
    def cell(value: str) -> str:
        # Prevent filenames and parser messages from injecting Markdown links or HTML.
        return re.sub(
            r"([\\|\x60*~\[\]])", r"\\\1", html.escape(plain(value), quote=False)
        )

    lines = [
        "| Status | Module | Rule | Location | Message |",
        "| --- | --- | --- | --- | --- |",
    ]
    for item in items:
        rule = item["rule"]
        row = [
            item["status"],
            rule.partition(".")[0],
            rule,
            location(item),
            item["message"],
        ]
        lines.append("| " + " | ".join(map(cell, row)) + " |")
    return "\n".join(lines) + "\n"
