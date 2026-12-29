"""Flat tabular checks on displayed decimal values. No TeX expansion."""

from __future__ import annotations

import re
from argparse import Namespace
from decimal import Decimal
from typing import NamedTuple

from .common import Report, strip_comments

BEGIN = re.compile(r"\\begin\s*\{(?P<env>tabular(?:\*|x|y)?)\}")
TABLE = re.compile(BEGIN.pattern + r"(?P<body>.*?)\\end\s*\{(?P=env)\}", re.S)
BRACES = re.compile(r"\\.|[{}]")
POSITION = re.compile(r"\s*(?:\[[^\]]*\]\s*)?")
REPEAT = re.compile(r"\s*\{\s*(\d{1,3})\s*\}")
AVG = re.compile(r"(?:avg|average|mean)\.?", re.I)
NUMBER = r"[+-]?(?:\d+(?:\.\d+)?|\.\d+)"
VALUE = re.compile(f"({NUMBER})(%?)(?:±{NUMBER}(%?))?")
HIGH = re.compile(r"↑|\b(?:Acc(?:uracy)?|F1|BLEU|ROUGE|PSNR)\b", re.I)
LOW = re.compile(r"↓|\b(?:Loss|PPL|MSE|MAE|Error|Latency)\b", re.I)
RULES = re.compile(
    r"\\(?:cmidrule(?:\([^)]*\))?|cline)\s*\{[^{}]*\}|"
    r"\\(?:toprule|bottomrule|hline|addlinespace)\b(?:\[[^\]]*\])?|\\specialrule(?:\s*\{[^{}]*\}){3}"
)
WRAPPER = re.compile(
    r"\\(?:textbf|underline|uline|mathrm|mathbf|text|textit|emph|textsc|sc|mathtt)\s*\{([^{}]*)\}"
)


class Cell(NamedTuple):
    value: Decimal
    digits: int
    percent: bool
    bold: bool
    underline: bool


def group(text: str, pos: int) -> tuple[str, int] | None:
    """Read a balanced TeX argument and the position immediately after it."""
    while pos < len(text) and text[pos].isspace():
        pos += 1
    if not text.startswith("{", pos):
        return None
    depth = 1
    for token in BRACES.finditer(text, pos + 1):
        if token[0] == "{":
            depth += 1
        elif token[0] == "}":
            depth -= 1
            if not depth:
                return text[pos + 1 : token.start()], token.end()
    return None


def column_count(spec: str, depth: int = 0) -> int | None:
    """Count repeats without allocating their expansion or executing TeX."""
    if depth > 8:
        return None
    pos = width = 0
    while pos < len(spec):
        symbol = spec[pos]
        pos += 1
        if symbol.isspace() or symbol == "|":
            continue
        if symbol in "lcrXLCRJ":
            width += 1
        elif symbol == "S":
            options = POSITION.match(spec, pos)
            assert options is not None
            pos = options.end()
            width += 1
        elif symbol in "@!<>pmb":
            modifier = group(spec, pos)
            if not modifier:
                return None
            pos = modifier[1]
            width += int(symbol in "pmb")
        elif symbol == "*":
            repeat = REPEAT.match(spec, pos)
            if not repeat or not 1 <= int(repeat[1]) <= 100:
                return None
            inner = group(spec, repeat.end())
            if not inner:
                return None
            pos = inner[1]
            columns = column_count(inner[0], depth + 1)
            if not columns:
                return None
            width += int(repeat[1]) * columns
        else:
            return None
        if width > 1024:
            return None
    return width or None


def preamble(env: str, body: str) -> tuple[str, int] | None:
    pos = 0
    if env != "tabular":
        width = group(body, pos)
        if not width or not width[0].strip():
            return None
        pos = width[1]
    placement = POSITION.match(body, pos)
    assert placement is not None
    return group(body, placement.end())


def clean(s: str) -> str:
    s = (
        s.replace(r"\#", "#")
        .replace(r"\&", "&")
        .replace(r"\_", "_")
        .replace("$", "")
        .replace(r"\%", "%")
        .replace(r"\pm", "±")
        .replace("−", "-")
    )
    s = s.replace(r"\;", "")
    s = s.replace(r"\uparrow", "↑").replace(r"\downarrow", "↓").replace(r"\,", "")
    s = re.sub(r"\\textsubscript\s*\{\s*(±\s*" + NUMBER + r")\s*\}", r"\1", s)
    for _ in range(4):
        s = WRAPPER.sub(r"\1", s)
        s = re.sub(r"\{\s*\\(?:bfseries|bf)\b\s*([^{}]*)\}", r"\1", s)
        s = re.sub(r"\^\{([\w.-]+)\}", r"^\1", s)
    s = re.sub(r"\^?(?:\*+|\\dagger|\{\\dagger\}|\{\*+\})\s*$", "", s)
    return s.strip()


def number(s: str) -> Cell | None:
    match = VALUE.fullmatch(re.sub(r"\s*±\s*", "±", clean(s)).replace(" %", "%"))
    if not match or len(match[1]) > 22:
        return None
    base = match[1]
    marked = s.split(r"\pm")[0].split("±")[0]
    return Cell(
        Decimal(base),
        len(base.partition(".")[2]),
        bool(match[2] or match[3]),
        bool(re.search(r"\\(?:textbf|mathbf|bf|bfseries)\b", marked)),
        bool(re.search(r"\\(?:underline|uline)\b", marked)),
    )


def direction(name: str, index: int, args: Namespace) -> int:
    selectors = {str(index), name.casefold(), "*"}
    hi = bool(args.higher_is_better & selectors)
    lo = bool(args.lower_is_better & selectors)
    if not (hi or lo):
        hi, lo = bool(HIGH.search(name)), bool(LOW.search(name))
    return int(hi) - int(lo)


def average(
    cells: list[Cell | None], reported: Cell | None, where: str, line: int, emit: Report
) -> None:
    numeric = [c for c in cells if c is not None]
    if (
        not reported
        or len(cells) < 2
        or len(numeric) != len(cells)
        or len({c.percent for c in numeric + [reported]}) != 1
    ):
        emit(
            "SKIP",
            "TABLE.AVG_INPUT",
            where + " needs two or more comparable numeric inputs",
            line,
        )
        return
    total = sum((c.value for c in numeric), Decimal(0))
    tolerance = Decimal("0.5").scaleb(-reported.digits)
    ok = abs(total - reported.value * len(cells)) <= tolerance * len(cells)
    emit(
        "PASS" if ok else "FAIL",
        "TABLE.AVG",
        f"{where} mean {total / len(cells):.6g}, printed {reported.value}",
        line,
    )


def block(
    rows: list[tuple[int, list[str]]], header: list[str], emit: Report, args: Namespace
) -> None:
    width = len(header)
    start = rows[0][0]
    for line, raw in rows:
        # Citation keys and a bare method alias in the label do not
        # contribute to a numeric comparison. Never expand a cell macro.
        label = re.sub(r"\\cite[pt]?\{[^{}]*\}", "", raw[0])
        label = re.sub(
            r"^\s*\\(?!multirow\b|multicolumn\b)[A-Za-z]+(?=[~\s]|$)", "", label
        )
        if any(re.search(r"[\\{}]", clean(x)) for x in [label, *raw[1:]]):
            emit(
                "SKIP",
                "TABLE.MACRO",
                "Merged cell or unsupported command in block",
                line,
            )
            return
    bad = [(line, len(row)) for line, row in rows if len(row) != width]
    if bad:
        for line, count in bad:
            emit(
                "FAIL", "TABLE.COLUMNS", f"Expected {width} cells, found {count}", line
            )
        return
    summaries = [(n, r) for n, r in rows if AVG.fullmatch(clean(r[0]))]
    body = [(n, r) for n, r in rows if not AVG.fullmatch(clean(r[0]))]
    if not body:
        emit("SKIP", "TABLE.NO_DATA", "No observations in this block", start)
        return
    data = [(n, [number(x) for x in r]) for n, r in body]
    if not any(any(cells[1:]) for _, cells in data):
        emit("SKIP", "TABLE.NO_VALUES", "No supported numeric observations", start)
        return
    emit("PASS", "TABLE.COLUMNS", f"{len(rows)} rows, {width} columns", start)
    avg_col = bool(AVG.fullmatch(header[-1].strip("↑↓ ")))
    if avg_col:
        # A parameter count is not a task score (common in PEFT papers).
        scores = [
            i
            for i in range(1, width - 1)
            if not re.fullmatch(
                r"#?\s*(?:trainable\s+)?param(?:eter)?s?\.?(?:\s*\([^)]*\))?",
                header[i],
                re.I,
            )
        ]
        for line, cells in data:
            average([cells[i] for i in scores], cells[-1], "Last column", line, emit)
    for i, name in enumerate(header[1:], 1):
        cells = [r[i] for _, r in data]
        if len(summaries) == 1:
            n, r = summaries[0]
            average(cells, number(r[i]), f"Column {i + 1}", n, emit)
        elif summaries:
            emit("SKIP", "TABLE.AVG_INPUT", "Multiple summary rows", start)
        numeric = [c for c in cells if c is not None]
        if not numeric:
            continue
        if len(numeric) != len(cells) or len({c.percent for c in numeric}) > 1:
            emit(
                "SKIP",
                "TABLE.MIXED",
                f"Column {i + 1} has missing, mixed or unsupported values",
                start,
            )
            continue
        if len({c.digits for c in numeric}) > 1:
            emit(
                "WARN", "TABLE.PRECISION", f"Column {i + 1} mixes decimal places", start
            )
        sign = direction(name, i + 1, args)
        if not sign:
            emit(
                "SKIP",
                "TABLE.DIRECTION",
                f"Column {i + 1} has no unique direction",
                start,
            )
            continue
        values = sorted((c.value for c in numeric), reverse=sign > 0)
        for (line, _), cell in zip(data, numeric):
            if cell.bold and cell.value != values[0]:
                emit("FAIL", "TABLE.BOLD", f"Column {i + 1} best is {values[0]}", line)
            if cell.underline:
                if (
                    len(values) < 2
                    or values[0] == values[1]
                    or (len(values) > 2 and values[1] == values[2])
                ):
                    emit(
                        "SKIP",
                        "TABLE.TIE",
                        f"Column {i + 1} has no unambiguous second rank",
                        line,
                    )
                elif cell.value != values[1]:
                    emit(
                        "FAIL",
                        "TABLE.UNDERLINE",
                        f"Column {i + 1} runner-up is {values[1]}",
                        line,
                    )


MERGE = re.compile(r"\\(multicolumn|multirow)\b")


def upper_labels(row: list[str], width: int, levels: int) -> list[str | None] | None:
    """Map a grouping row to physical columns. Group titles are not metrics."""
    labels: list[str | None] = []
    for raw in row:
        cell = raw.strip()
        command = MERGE.match(cell)
        if command:
            pos = command.end()
            args = []
            for _ in range(3):
                arg = group(cell, pos)
                if not arg:
                    return None
                args.append(arg[0].strip())
                pos = arg[1]
            if cell[pos:].strip() or not re.fullmatch("[1-9][0-9]{0,3}", args[0]):
                return None
            span = int(args[0])
            if command[1] == "multicolumn":
                if span > width - len(labels):
                    return None
                labels.extend([None] * span)
                continue
            if span != levels:
                return None
            cell = args[2]
        labels.append(clean(cell))
    return labels if len(labels) == width else None


def grouped_header(rows: list[tuple[int, list[str]]], width: int) -> list[str] | None:
    """Accept a flat final row only after structurally consistent upper rows."""
    leaves = rows[-1][1]
    if len(leaves) != width or any(MERGE.search(s) for s in leaves):
        return None
    header = [clean(s) for s in leaves]
    for i, (_, row) in enumerate(rows[:-1]):
        if not any(MERGE.search(s) for s in row):
            return None
        parents = upper_labels(row, width, len(rows) - i)
        if parents is None:
            return None
        for j, label in enumerate(parents):
            if not header[j] and label:
                header[j] = label
    if any(re.search(r"[\\{}]", s) or number(s) for s in header[1:]) or re.search(
        r"[\\{}]", header[0]
    ):
        return None
    return header


def analyze(match: re.Match[str], text: str, emit: Report, args: Namespace) -> None:
    start = text.count("\n", 0, match.start()) + 1
    body = match["body"]
    parsed = preamble(match["env"], body)
    if not parsed:
        emit(
            "SKIP",
            "TABLE.SYNTAX",
            "Missing or malformed width or column declaration",
            start,
        )
        return
    spec, offset = parsed
    raw = body[offset:]
    body_start = match.start("body") + offset
    width = column_count(spec)
    if width is None or re.search(r"\\(?:begin|end|iftoggle|ifthenelse)\b", raw):
        emit(
            "SKIP",
            "TABLE.SPEC",
            "Unsupported column layout, repeat limit, conditional or nested environment",
            start,
        )
        return
    header = None
    groups = []
    for part in re.finditer(
        r"(?:\A|\\midrule\b(?:\[[^\]]*\])?)(.*?)(?=\\midrule\b|\Z)", raw, re.S
    ):
        rows = []
        for m in re.finditer(r"(.*?)(?:\\\\(?:\[[^\]]*\])?|\Z)", part[1], re.S):
            chunk = RULES.sub("", m[1])
            if not chunk.strip():
                continue
            offset = body_start + part.start(1) + m.start(1)
            line = (
                text.count("\n", 0, offset)
                + 1
                + chunk[: len(chunk) - len(chunk.lstrip())].count("\n")
            )
            rows.append((line, re.split(r"(?<!\\)&", chunk.strip())))
        if not rows:
            continue
        if header is None and any(MERGE.search(x) for x in rows[0][1]):
            # Never consume observations as subheaders without a midrule.
            if len(rows) > 1 and part.end() < len(raw):
                header = grouped_header(rows, width)
            if header is None:
                emit(
                    "SKIP",
                    "TABLE.HEADER",
                    "No unambiguous flat subheader before midrule",
                    rows[0][0],
                )
                return
            continue
        if header is None:
            line, labels = rows.pop(0)
            header = [clean(x) for x in labels]
            if any("\\" in x or "{" in x or "}" in x for x in header) or any(
                number(x) for x in labels[1:]
            ):
                emit("SKIP", "TABLE.HEADER", "Complex, merged or unclear header", line)
                return
            if len(header) != width and re.search(r"\\(?:multirow|multicolumn)\b", raw):
                emit(
                    "SKIP",
                    "TABLE.MACRO",
                    "Merged cells and inconsistent column layout",
                    line,
                )
                return
            if len(header) != width:
                emit(
                    "FAIL",
                    "TABLE.COLUMNS",
                    "Header and column specification differ",
                    line,
                )
                return
        if rows:
            groups.append(rows)
    if header is None:
        return
    # A booktabs rule before the sole summary often separates it visually
    # from the observations. Do not infer scope across multiple groups.
    if (
        len(groups) == 2
        and len(groups[1]) == 1
        and AVG.fullmatch(clean(groups[1][0][1][0]))
        and not any(AVG.fullmatch(clean(r[0])) for _, r in groups[0])
    ):
        groups = [groups[0] + groups[1]]
    for rows in groups:
        if all(AVG.fullmatch(clean(r[0])) for _, r in rows):
            emit(
                "SKIP",
                "TABLE.AVG_SCOPE",
                "No unique adjacent data block for summary",
                rows[0][0],
            )
            continue
        block(rows, header, emit, args)


def run(text: str, emit: Report, args: Namespace) -> None:
    text = strip_comments(text)
    matches = list(TABLE.finditer(text))
    if len(matches) != len(BEGIN.findall(text)):
        emit(
            "SKIP",
            "TABLE.SYNTAX",
            "Unsupported tabular preamble or unmatched delimiter",
        )
    if not matches and not BEGIN.search(text):
        emit("SKIP", "TABLE.NONE", "No flat tabular environment")
    for match in matches:
        before = len(emit.items)
        analyze(match, text, emit, args)
        if before == len(emit.items):
            emit("SKIP", "TABLE.EMPTY", "Empty table or header only")
