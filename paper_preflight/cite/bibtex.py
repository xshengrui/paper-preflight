"""A cursor-based reader for bibliography data, with no TeX execution or file I/O."""

from __future__ import annotations

import re
import unicodedata
from typing import Iterator, NoReturn

ACCENTS = dict(
    zip(
        "'`^\"~= .uvHckrbd",
        "\u0301\u0300\u0302\u0308\u0303\u0304 \u0307\u0306\u030c\u030b\u0327\u0328\u030a\u0331\u0323",
    )
)
LETTERS = {
    "ss": "ß",
    "ae": "æ",
    "oe": "œ",
    "aa": "å",
    "o": "ø",
    "l": "ł",
    "i": "i",
    "j": "j",
    "AE": "Æ",
    "OE": "Œ",
    "AA": "Å",
    "O": "Ø",
    "L": "Ł",
    "LaTeX": "LaTeX",
    "TeX": "TeX",
}
ACCENT = re.compile(
    r"""\\(['`^"~=.\-uvHckrbd])(?:\s*\{\\?([^\W\d_])\}|(?:\s+|(?<![a-zA-Z]))\\?([^\W\d_]))"""
)
COMMAND = re.compile(r"\\([a-zA-Z]+)(?:\{\})?|\\([&%_$#~{} ])")


def decode(value: str) -> str:
    def accent(m: re.Match[str]) -> str:
        return (m[2] or m[3]) + ACCENTS.get(m[1], "")

    def command(m: re.Match[str]) -> str:
        if m[2]:
            return m[2]
        if m[1] in ("textit", "textbf", "emph", "mathrm", "textsc", "url", "doi"):
            return ""
        return LETTERS.get(m[1], m[0])

    value = ACCENT.sub(accent, value)
    value = COMMAND.sub(
        command, value.replace("~", " ").replace("---", "—").replace("--", "–")
    )
    return unicodedata.normalize(
        "NFC", " ".join(value.replace("{", "").replace("}", "").split())
    )


REFERENCE_ID = re.compile(r"\b10\.\d{4,9}/|\b(?:doi|arxiv)\s*:|arxiv\.org/", re.I)
YEAR = r"(?:1[5-9]|20)\d{2}"
AUTHOR_TITLE = re.compile(
    r"^(?:[\w'-]+,\s*[A-Z]\.|[A-Z]\.\s+[\w'-]+\.|[\w'-]+(?:\s+[\w'-]+){0,3}\s+[–—-])\s+\S"
)
EXPORT = re.compile(
    r"^(?:exported|generated|created)\b|^(?:zotero|jabref|mendeley)\b", re.I
)


def citation_line(line: str, seen_entry: bool) -> bool:
    if REFERENCE_ID.search(line):
        return True
    # A date in an export banner is not a publication year.
    if not seen_entry and EXPORT.match(line):
        return False
    if seen_entry and re.search(rf"\b{YEAR}\b", line):
        return True
    return bool(
        re.search(rf"\({YEAR}[a-z]?\)|\b{YEAR}[a-z]?[.,:]\s+\S", line)
        or AUTHOR_TITLE.match(line)
    )


class Reader:
    """Consume tokens without mistaking nested braces or quoted commas for separators."""

    def __init__(self, text: str) -> None:
        self.text = text
        self.pos = 0
        self.macros: dict[str, str] = {}

    def fail(self, reason: str) -> NoReturn:
        raise ValueError(
            f"BibTeX line {self.text.count(chr(10), 0, self.pos) + 1}: {reason}"
        )

    def match(self, pattern: str) -> str:
        m = re.compile(pattern).match(self.text, self.pos)
        if m:
            self.pos = m.end()
            return m[0]
        return ""

    def skip(self) -> None:
        self.match(r"(?:\s+|%[^\n]*)*")

    def token(self, pat: str, reason: str) -> str:
        self.skip()
        token = self.match(pat)
        if not token:
            self.fail(reason)
        return token

    def group(self, stop: str) -> str:
        start = self.pos
        level = 0
        while self.pos < len(self.text):
            c = self.text[self.pos]
            self.pos += 1
            if c == "\\":
                self.pos += 1
            elif c == stop and level == 0:
                return self.text[start : self.pos - 1]
            elif c == "{":
                level += 1
            elif c == "}":
                if not level:
                    self.fail("unbalanced brace")
                level -= 1
        self.fail("unclosed group")

    def value(self) -> str:
        parts = []
        length = 0
        while True:
            self.skip()
            op = self.match(r'[{"]')
            if op:
                v = self.group("}" if op == "{" else '"')
            else:
                name = self.token(r"[^\s,})#%]+", "missing value")
                v = self.macros.get(name.casefold(), name)
            length += len(v)
            if length > 1_000_000:
                self.fail("expanded field too long")
            parts.append(v)
            self.skip()
            if not self.match("#"):
                return "".join(parts)

    def entries(self) -> Iterator[tuple[str, dict[str, str]]]:
        seen_entry = False
        while self.pos < len(self.text):
            self.skip()
            if self.pos == len(self.text):
                break
            if not self.match("@"):
                end = self.text.find("\n", self.pos)
                if end < 0:
                    end = len(self.text)
                line = self.text[self.pos : end].strip()
                # BibTeX permits prose outside entries. Preserve the mixed-input
                # error for citation signals and orphan keys between records.
                if not line.startswith("#"):
                    marker = re.search(r"(?<!\w)@[\w-]+\s*[{(]", line)
                    if marker:
                        end = self.pos + marker.start()
                        line = line[: marker.start()].strip()
                    if citation_line(line, seen_entry) or (
                        seen_entry
                        and re.fullmatch(r"[\w:.-]+", line)
                        and self.text[end:].lstrip().startswith("@")
                    ):
                        self.fail(
                            "Unexpected reference outside an entry. Split BibTeX and plain text into separate files."
                        )
                self.pos = end
                continue
            seen_entry = True
            kind = self.token(r"[\w-]+", "expected entry type").lower()
            stop = "}" if self.token(r"[{(]", "expected opening brace") == "{" else ")"
            if kind in ("comment", "preamble"):
                self.group(stop)
                continue
            if kind != "string":
                key = self.token(r"[^\s,{}()]+", "missing citation key")
                self.token(",", "expected comma after key")
            fields = {}
            while True:
                self.skip()
                if self.match(re.escape(stop)):
                    break
                if self.match(","):
                    continue
                name = self.token(r"[\w:.-]+", "expected field name").lower()
                if name in fields:
                    self.fail("duplicate field")
                self.token("=", "expected equals sign")
                fields[name] = self.value()
                if self.text[self.pos : self.pos + 1] not in (",", stop):
                    self.fail("expected comma or closing delimiter")
            if kind == "string":
                self.macros.update(fields)
            else:
                yield key, fields
