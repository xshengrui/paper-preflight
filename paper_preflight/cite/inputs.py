"""Read one record at a time. Never infer a title search from unstructured prose."""

from __future__ import annotations

import csv
import io
import re
from typing import Any
from urllib.parse import unquote

from .bibtex import Reader, decode

FIELDS = ("title", "author", "year", "journal")
DOI_TOKEN = re.compile(r"10\.[0-9]{4,9}/\S+")
DOI = re.compile(r'10\.[0-9]{4,9}/[^\s"<>?#\\\x00-\x1f\x7f]+')
# Capture the whole token first. Never store query parameters in a report or cache.
DOI_TAIL = re.compile(
    r'[\s"<>?#\\\x00-\x1f\x7f]|%(?:25)*(?:3f|23)|&(?:utm_\w+|ref|fbclid|gclid)=',
    re.IGNORECASE,
)
ARXIV = re.compile(
    r"(?:[0-9]{2}(?:0[1-9]|1[0-2])\.[0-9]{4,5}|[a-zA-Z.-]+/[0-9]{7})(?:v[1-9]\d*)?",
    re.IGNORECASE,
)
ARX_PREFIX = r"(?:arxiv\s*:\s*|(?:https?://)?(?:www\.)?arxiv\.org/(?:abs|pdf)/)"
ARX_LINE = re.compile(ARX_PREFIX + r"([^\s,\])]+)", re.IGNORECASE)
DOI_PREFIX = r"(?:doi\s*:\s*|https?://(?:dx\.)?doi\.org/)"
PARTICLES = {
    "da",
    "de",
    "del",
    "della",
    "den",
    "der",
    "des",
    "di",
    "dos",
    "du",
    "la",
    "le",
    "van",
    "von",
    "zu",
    "zur",
    "ten",
    "ter",
    "al",
}


def doi_only(text: str) -> str:
    return (
        unquote(re.sub("^" + DOI_PREFIX, "", text.strip(), flags=re.IGNORECASE))
        .strip()
        .lower()
    )


def surname(author: str) -> str:
    # A corporate first author cannot be compared to a family name.
    if author.strip().startswith("{") and re.match(
        r"^\{[^{}]+\}(?:\s+and\s+|$)", author.strip(), re.IGNORECASE
    ):
        return ""
    first = re.split(
        r"\s+(?:and|&|et\s+al\.?)(?:\s+|$)",
        author.strip(),
        maxsplit=1,
        flags=re.IGNORECASE,
    )[0]
    if re.fullmatch(r"\{.*\}", first):
        return ""
    first = decode(first)
    if "," in first:
        return first.split(",", 1)[0].strip()
    parts = first.split()
    if not parts:
        return ""
    while len(parts) > 1 and parts[-1].rstrip(".").lower() in (
        "jr",
        "sr",
        "ii",
        "iii",
        "iv",
    ):
        parts.pop()
    i = len(parts) - 1
    while i and parts[i - 1].lower() in PARTICLES:
        i -= 1
    return " ".join(parts[i:])


def record(label: str, fields: dict[str, str]) -> dict[str, Any]:
    data: dict[str, Any] = {k: decode(fields.get(k, "").strip()) for k in FIELDS}
    data["author"] = surname(fields.get("author", ""))
    data["journal"] = data["journal"] or decode(
        fields.get("booktitle", "") or fields.get("journaltitle", "")
    )
    if not data["year"] and re.match(r"^\d{4}\b", fields.get("date", "")):
        data["year"] = fields["date"][:4]
    url = fields.get("url", "").strip()
    doi = fields.get("doi", "").strip()
    if not doi and re.match(DOI_PREFIX, url, re.IGNORECASE):
        doi = url
    doi = doi_only(doi.replace(r"\_", "_").replace(r"\%", "%").replace(r"\&", "&"))
    tail = DOI_TAIL.search(doi) if doi.startswith("10.") else None
    if tail:
        doi = doi[: tail.start()]
    eprint = fields.get("arxiv", "").strip()
    archive = fields.get("archiveprefix", fields.get("eprinttype", "")).lower()
    if not eprint and archive in ("", "arxiv"):
        eprint = fields.get("eprint", "").strip()
    if re.match(ARX_PREFIX, doi, re.IGNORECASE):
        eprint, doi = doi, ""
    if doi.startswith("10.48550/arxiv."):
        # This DOI namespace identifies arXiv deposits, not a journal version.
        eprint, doi = doi[len("10.48550/arxiv.") :], ""
    if ARXIV.fullmatch(doi):
        eprint, doi = doi, ""
    if not eprint:
        for k in ("url", "note", "howpublished", "journal"):
            m = ARX_LINE.search(fields.get(k, ""))
            if m:
                eprint = m[1].rstrip(".,;}")
                break
    eprint = re.split(r"[?#]", eprint, maxsplit=1)[0]
    eprint = (
        re.sub("^" + ARX_PREFIX, "", eprint, flags=re.IGNORECASE)
        .lower()
        .removesuffix(".pdf")
    )
    if tail:
        data["doi_tail"] = True
    return dict(label=label, doi=doi, arxiv=eprint, **data)


def plain(line: str, i: int) -> dict[str, str]:
    parts = [x.strip() for x in line.split("|")]
    if len(parts) in (4, 5):
        return dict(zip(("author", "year", "title", "journal", "doi"), parts))
    if len(parts) > 1:
        raise ValueError(
            f"Line {i}: use author | year | title | journal | DOI or arXiv"
        )
    line = re.sub(r"^\s*\[\d+\]\s*", "", line)
    hits = DOI_TOKEN.findall(line)
    arx = ARX_LINE.findall(line)
    if len(hits) > 1 or len(arx) > 1:
        raise ValueError(f"Line {i}: put one reference per line")
    doi = hits[0].rstrip(".,;，。；]") if hits else ""
    while doi.endswith(")") and doi.count(")") > doi.count("("):
        doi = doi[:-1]
    data = {"doi": doi, "arxiv": arx[0].rstrip(".,;") if arx else ""}
    if not doi and re.fullmatch(r"10\.\d+/\S*", line):
        data["doi"] = line
    if ARXIV.fullmatch(line):
        data["arxiv"] = line
    if not doi:
        m = re.search(r"(?:^|\s)(?:" + DOI_PREFIX + r")(\S+)", line, re.IGNORECASE)
        if m:
            data["doi"] = m[1].rstrip(".,;")
    text = ARX_LINE.sub("", line)
    text = re.sub(
        r"(?:" + DOI_PREFIX + r")?10\.\d{4,9}/\S+", "", text, flags=re.IGNORECASE
    ).strip(" ,.;")
    apa = re.fullmatch(
        r"(.+?)\s*\((\d{4})[a-z]?\)\.?\s+(.+?)(?:\.\s+([^,]+)(?:,.*)?)?", text
    )
    ieee = re.fullmatch(
        r'(.+?),\s*["“](.+?)[,.]?["”],?\s*(?:in\s+)?([^,]*?)(?:,.*)?\b((?:19|20)\d{2})\b.*',
        text,
        re.IGNORECASE,
    )
    if apa:
        data.update(author=apa[1], year=apa[2], title=apa[3], journal=apa[4] or "")
    elif ieee:
        data.update(
            author=ieee[1].split(",")[0],
            title=ieee[2],
            journal=ieee[3].strip(),
            year=ieee[4],
        )
    elif arx:
        # Common preprint lines end in "arXiv:ID, YYYY".
        m = re.fullmatch(
            r"(.+? et al|.+?\w{2})\.\s+(.+?)\.?\s*(?:arxiv preprint\s*)?,?\s*((?:19|20)\d{2})",
            text,
            re.IGNORECASE,
        )
        if m:
            data.update(author=m[1].removesuffix(" et al"), title=m[2], year=m[3])
    return data


def parse(text: str, kind: str = "auto") -> list[dict[str, Any]]:
    text = text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    if not text.strip():
        raise ValueError("Empty input")
    if kind == "auto":
        kind = (
            "bib"
            if re.search(r"(?m)^\s*@[\w-]+\s*[{(]", text)
            else "tsv"
            if "\t" in text
            else "text"
        )
    if kind == "bib":
        rows = []
        keys = set()
        for k, f in Reader(text).entries():
            if k in keys:
                raise ValueError("Duplicate BibTeX citation key")
            keys.add(k)
            rows.append(record(k, f))
    elif kind == "tsv":
        reader = csv.reader(io.StringIO(text.strip("\n ")), delimiter="\t", strict=True)
        header = [s.strip().lower() for s in next(reader)]
        if not set(header) & {"doi", "arxiv", "title", "eprint"} or len(
            set(header)
        ) != len(header):
            raise ValueError("Use unique TSV headers including doi, arxiv or title")
        rows = []
        for i, cols in enumerate(reader, 1):
            if not cols:
                continue
            if len(cols) != len(header):
                raise ValueError(f"TSV row {i}: wrong column count")
            rows.append(record(str(i), dict(zip(header, cols))))
    else:
        rows = [
            record(str(i), plain(line.strip(), i))
            for i, line in enumerate(text.splitlines(), 1)
            if line.strip()
        ]
    if not rows:
        raise ValueError("No references found")
    return rows
