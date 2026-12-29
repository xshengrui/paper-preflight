"""Route stable identifiers first. Never promote a weak search result to evidence."""

from __future__ import annotations

import html
import re
import unicodedata
from difflib import SequenceMatcher
from typing import Any, Sequence

from .inputs import ARXIV, DOI, DOI_TAIL, FIELDS
from .sources import Registry
from .venues import event_conflicts, venue

Crossref = Registry  # compatibility with the v1 Python examples


def normal(value: str) -> str:
    value = html.unescape(re.sub(r"</?(?:i|b|sup|sub|italic)>", "", value))
    # Preserve the difference between 3.5 and 35, and negative vs positive values.
    value = re.sub(r"(?<=\d)\.(?=\d)", "·", value)
    value = re.sub(r"(?<!\w)[−-](?=\d)", "−", value)
    return "".join(
        c
        for c in unicodedata.normalize("NFKC", value).casefold()
        if c.isalnum() or c in "+=<>%·−"
    )


def route(row: dict[str, Any], client: Registry) -> tuple[str, str]:
    if row["doi"]:
        return "crossref", row["doi"]
    if row["arxiv"]:
        return "arxiv", row["arxiv"]
    if client.title_lookup and row["title"] and re.fullmatch(r"\d{4}", row["year"]):
        return "openalex", row["year"] + " " + " ".join(row["title"].casefold().split())
    return "", ""


def compare(
    row: dict[str, Any], data: dict[str, Any], fields: Sequence[str], r: dict[str, Any]
) -> None:
    r["registered"] = data
    for field in fields:
        a, b = row[field], data.get(field, "")
        if not normal(a) or not normal(b):
            r["missing"].append(field)
        elif field == "journal" and (
            reasons := event_conflicts(a, b, data.get("year", ""))
        ):
            r["conflicts"][field] = [a, b]
            r["note"] = " / ".join(reasons)
        elif a == b:
            r["matches"][field] = "exact"
        elif normal(a) == normal(b):
            r["matches"][field] = "normalized"
        elif field == "journal" and (alias := venue(a)) and alias == venue(b):
            r["matches"][field] = "alias:" + alias
        elif field == "year" and a in data.get("years", []):
            r["matches"][field] = "alternate publication date"
        else:
            r["conflicts"][field] = [a, b]
    if r["conflicts"]:
        r["status"] = "mismatch"
    elif not r["missing"]:
        r["status"] = "review"


def check(row: dict[str, Any], client: Registry) -> dict[str, Any]:
    src, key = route(row, client)
    r: dict[str, Any] = {
        "input": row,
        "source": src,
        "status": "unverified",
        "http": None,
        "conflicts": {},
        "matches": {},
        "missing": [],
        "registered": {},
        "candidates": [],
        "note": "",
    }
    if row.get("doi_tail") or (src == "crossref" and DOI_TAIL.search(key)):
        # A confirmed base identifier is only a suggestion. The submitted token
        # remains invalid even if the clean record is already in the cache.
        clean = DOI_TAIL.split(key, maxsplit=1)[0]
        r.update(
            status="invalid",
            note="DOI contains tracking parameters, a fragment or an illegal suffix",
        )
        if src == "crossref":
            r["input"] = dict(row, doi=clean, doi_tail=True)
        pattern = ARXIV if src == "arxiv" else DOI
        if len(clean) <= 1024 and pattern.fullmatch(clean):
            candidate = client.lookup(src, clean)
            if (
                candidate.get("http") == 200
                and candidate.get("records")
                and not candidate.get("error")
            ):
                r["candidate"] = ("10.48550/arxiv." if src == "arxiv" else "") + clean
                r["note"] += " / Verify " + r["candidate"]
        return r
    if not src:
        r["note"] = "Missing DOI/arXiv ID. " + (
            "Title and four-digit year required."
            if client.title_lookup
            else "Title search is off."
        )
        return r
    if (src == "crossref" and not DOI.fullmatch(key)) or (
        src == "arxiv" and not ARXIV.fullmatch(key)
    ):
        r.update(status="invalid", note=f"Check {src} identifier syntax")
        return r
    if src == "openalex" and not normal(row["title"]):
        r["note"] = "No searchable title"
        return r
    if len(key) > 1024:
        r["note"] = "Query too long"
        return r
    result = client.lookup(src, key)
    r["http"] = result.get("http")
    if result.get("error"):
        r["note"] = result["error"]
        return r
    if src == "crossref" and r["http"] == 404:
        r.update(status="invalid", note="Crossref 404 — check identifier and registry")
        if key.endswith(".pdf") and DOI.fullmatch(key[:-4]):
            candidate = client.lookup(src, key[:-4])
            if candidate.get("records"):
                r["candidate"] = key[:-4]
                r["note"] += " / Possible suffix error. Verify " + key[:-4]
        return r
    records = result.get("records", [])
    if not records:
        if src == "arxiv" and result.get("total") == 0:
            r.update(status="invalid", note="No record for this arXiv ID/version")
        else:
            r["note"] = "No confirmed match"
        return r
    if src == "openalex":
        title = normal(row["title"])
        r["total_candidates"] = result["total"]
        r["candidates"] = [
            dict(
                x,
                similarity=round(
                    SequenceMatcher(
                        None, title, normal(x["title"]), autojunk=False
                    ).ratio(),
                    4,
                ),
            )
            for x in records
        ]
        work = records[0]
        # Only an exact normalized title can establish identity. The displayed
        # similarity score is diagnostic, never a rounded decision boundary.
        if (
            len(records) != 1
            or result["total"] != 1
            or len(title) < 12
            or normal(work["title"]) != title
            or row["year"] != work["year"]
            or (
                row["author"]
                and work["author"]
                and normal(row["author"]) != normal(work["author"])
            )
        ):
            r.update(status="ambiguous", note="Confirm work identity before comparing")
            return r
    compare(row, records[0], FIELDS[:3] if src == "arxiv" else FIELDS, r)
    if src == "arxiv":
        r["note"] = "First posting year. Venue not checked."
    return r
