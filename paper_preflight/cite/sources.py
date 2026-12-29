"""Pinned read-only endpoints. Only bibliographic fields enter the replay cache."""

from __future__ import annotations

import http.client
import json
import re
import time
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import quote, urlencode

from .inputs import DOI, DOI_TAIL, surname

HOSTS = {
    "crossref": "api.crossref.org",
    "arxiv": "export.arxiv.org",
    "openalex": "api.openalex.org",
}
INTERVAL = {"crossref": 1.0, "arxiv": 3.1, "openalex": 1.0}
LIMIT = 5_000_000


def string(value: object) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise TypeError("bad field")
    return " ".join(value.split())


def crossref(m: dict[str, Any], doi: str) -> dict[str, Any]:
    if m["DOI"].lower() != doi:
        raise ValueError("wrong DOI")

    def first(k: str) -> Any:
        values = m.get(k) or []
        if not isinstance(values, list):
            raise TypeError(k)
        return values[0] if values else ""

    years = []
    for k in ("published", "published-print", "published-online", "issued"):
        parts = (m.get(k) or {}).get("date-parts")
        if parts and parts[0] and re.fullmatch(r"\d{4}", str(parts[0][0])):
            years.append(str(parts[0][0]))
    return {
        "title": string(first("title")),
        "author": string((first("author") or {}).get("family")),
        "year": years[0] if years else "",
        "years": sorted(set(years)),
        "journal": string(first("container-title")),
        "url": "https://doi.org/" + quote(doi, safe="/"),
    }


def atom(body: bytes, key: str) -> list[dict[str, Any]]:
    if b"<!DOCTYPE" in body.upper():
        raise ValueError("unexpected document")
    feed = ET.fromstring(body)
    if feed.tag != "{http://www.w3.org/2005/Atom}feed":
        raise ValueError("not Atom")
    entries = feed.findall("{*}entry")
    if not entries and feed.findtext("{*}totalResults") == "0":
        return []
    if len(entries) != 1:
        raise ValueError("unexpected entry count")
    e = entries[0]
    ident = string(e.findtext("{*}id")).lower().split("/abs/")[-1]
    if ident != key and re.sub(r"v\d+$", "", ident) != key:
        raise ValueError("wrong arXiv version")
    published = string(e.findtext("{*}published"))
    return [
        {
            "title": string(e.findtext("{*}title")),
            "author": surname(string(e.findtext("{*}author/{*}name"))),
            "year": published[:4] if published[:4].isdigit() else "",
            "journal": "",
            "url": "https://arxiv.org/abs/" + key,
            "returned_id": ident,
        }
    ]


def openalex(payload: dict[str, Any]) -> tuple[list[dict[str, Any]], int]:
    works = payload["results"]
    total = int(payload["meta"]["count"])
    if not isinstance(works, list) or total < len(works):
        raise ValueError("bad search")
    records = []
    for item in works:
        wid = string(item["id"])
        if not re.fullmatch(r"https://openalex.org/W\d+", wid):
            raise ValueError("bad work identifier")
        author = ((item.get("authorships") or [{}])[0].get("author") or {}).get(
            "display_name"
        )
        locations = [item.get("primary_location") or {}] + (item.get("locations") or [])
        venues = [
            x["source"]
            for x in locations
            if x.get("source")
            and x["source"].get("type") in ("conference", "journal", "book series")
        ]
        venue = venues[0].get("display_name") if venues else None
        doi = string(item.get("doi"))
        records.append(
            {
                "title": string(item.get("title")),
                "author": surname(string(author)),
                "year": str(item.get("publication_year") or ""),
                "journal": string(venue),
                "url": doi
                if re.fullmatch(r'https://doi\.org/10\.\d{4,9}/[^\s<>"]+', doi)
                else wid,
                "work": wid,
            }
        )
    return records, total


def delay_after(header: str | None, attempt: int) -> float:
    if not header:
        return float(2**attempt)
    try:
        return max(1, int(header))
    except (TypeError, ValueError):
        try:
            return max(1, parsedate_to_datetime(header).timestamp() - time.time())
        except (TypeError, ValueError, OverflowError, AttributeError):
            return float(2**attempt)


def endpoint(source: str, key: str, mailto: str) -> str:
    if source == "crossref":
        if not DOI.fullmatch(key) or DOI_TAIL.search(key):
            raise ValueError("Unsafe DOI suffix or invalid identifier")
        return (
            "/works/"
            + quote(key, safe="/")
            + ("?" + urlencode({"mailto": mailto}) if mailto else "")
        )
    if source == "arxiv":
        return "/api/query?id_list=" + quote(key, safe="/")
    year, title = key.split(" ", 1)
    # Filter separators have their own grammar even after URL encoding.
    title = re.sub(r"[,|+]", " ", title)
    return "/works?" + urlencode(
        {
            "filter": f"title.search:{title},publication_year:{year}",
            "per_page": 10,
            "select": "id,title,authorships,publication_year,primary_location,locations,doi",
        }
    )


def decode_response(
    source: str, key: str, body: bytes
) -> tuple[list[dict[str, Any]], int]:
    if source == "arxiv":
        records = atom(body, key)
    elif source == "crossref":
        records = [crossref(json.loads(body)["message"], key)]
    else:
        return openalex(json.loads(body))
    return records, len(records)


BAD_DATA = (
    ValueError,
    TypeError,
    AttributeError,
    IndexError,
    KeyError,
    ET.ParseError,
    RecursionError,
    OverflowError,
)


def validate_snapshot(source: str, key: str, item: dict[str, Any]) -> None:
    """Reject malformed evidence instead of accepting a partial or unrelated hit."""
    if not isinstance(item, dict):
        raise TypeError("Expected response object")
    if isinstance(item.get("error"), str) and item["error"]:
        return
    if source == "crossref" and item.get("http") == 404:
        return
    works = item.get("records")
    total = item.get("total")
    if (
        item.get("http") != 200
        or not isinstance(works, list)
        or not isinstance(total, int)
        or total < len(works)
        or (source != "openalex" and total != len(works))
        or (source != "openalex" and len(works) > 1)
        or (source == "crossref" and not works)
    ):
        raise ValueError("Bad fixture response")
    for record in works:
        if not isinstance(record, dict) or not all(
            isinstance(record.get(k), str)
            for k in ("author", "title", "journal", "year", "url")
        ):
            raise ValueError("Bad fixture record")
        url = record["url"]
        if source == "crossref" and url != "https://doi.org/" + quote(key, safe="/"):
            raise ValueError("Fixture DOI mismatch")
        if source == "arxiv" and url != "https://arxiv.org/abs/" + key:
            raise ValueError("Fixture arXiv mismatch")
        if source == "openalex" and not re.fullmatch(
            r"https://(?:openalex\.org/W\d+|doi\.org/10\.\d{4,9}/\S+)", url
        ):
            raise ValueError("Unexpected candidate URL")
        years = record.get("years", [])
        if not isinstance(years, list) or not all(isinstance(y, str) for y in years):
            raise ValueError("Expected list of years")


class Registry:
    def __init__(
        self,
        mailto: str = "",
        timeout: float = 8,
        fixture: dict[str, Any] | None = None,
        title_lookup: bool = False,
    ) -> None:
        self.mailto = mailto
        self.timeout = timeout
        self.fixture = fixture
        self.title_lookup = title_lookup
        self.cache: dict[str, dict[str, Any]] = {}
        self.connections: dict[str, http.client.HTTPSConnection] = {}
        self.next_request: dict[str, float] = {}
        self.paused: set[str] = set()
        self.attempts: list[dict[str, Any]] = []
        if (
            fixture is not None
            and "schema" in fixture
            and (
                fixture["schema"] != 2 or not isinstance(fixture.get("responses"), dict)
            )
        ):
            raise ValueError("Unsupported fixture")

    @property
    def connection(self) -> http.client.HTTPSConnection:
        return self.connect("crossref")

    @connection.setter
    def connection(self, conn: http.client.HTTPSConnection) -> None:
        self.connections["crossref"] = conn

    def connect(self, source: str) -> http.client.HTTPSConnection:
        if source not in self.connections:
            self.connections[source] = http.client.HTTPSConnection(
                HOSTS[source], timeout=self.timeout
            )
        return self.connections[source]

    def close(self) -> None:
        for conn in self.connections.values():
            conn.close()

    def replay(self, source: str, key: str, cache_key: str) -> dict[str, Any]:
        if self.fixture is None:
            raise ValueError("Replay requires a fixture")
        if "schema" in self.fixture:
            item = self.fixture["responses"].get(cache_key)
            if item is None:
                return {"error": "Offline: no matching snapshot record"}
            if not isinstance(item, dict):
                raise ValueError("Expected fixture record")
            validate_snapshot(source, key, item)
            return item
        if source != "crossref" or key not in self.fixture:
            return {"error": "Offline: no matching snapshot record"}
        raw = self.fixture[key]
        if raw == 404:
            return {"http": 404}
        try:
            return {"http": 200, "records": [crossref(raw, key)], "total": 1}
        except BAD_DATA:
            return {"error": "invalid metadata"}

    def lookup(self, source: str, key: str) -> dict[str, Any]:
        cache_key = f"{source}:{key}"
        if cache_key not in self.cache:
            if self.fixture is not None:
                result = self.replay(source, key, cache_key)
            elif source in self.paused:
                result = {"error": "source paused after rate limit"}
            else:
                result = self.request(source, key)
            self.cache[cache_key] = result
        return self.cache[cache_key]

    def request(self, source: str, key: str) -> dict[str, Any]:
        path = endpoint(source, key, self.mailto)
        agent = "paper-preflight/1.2.0" + (
            f" (mailto:{self.mailto})" if self.mailto and source == "crossref" else ""
        )
        headers = {
            "User-Agent": agent,
            "Accept": "application/atom+xml"
            if source == "arxiv"
            else "application/json",
        }
        for attempt in range(3):
            time.sleep(max(0, self.next_request.get(source, 0) - time.monotonic()))
            start = time.monotonic()
            self.next_request[source] = start + INTERVAL[source]
            event = {"source": source, "key": key, "attempt": attempt + 1}
            self.attempts.append(event)
            delay = 2**attempt
            conn = self.connect(source)
            try:
                conn.request("GET", path, headers=headers)
                resp = conn.getresponse()
                event["http"] = resp.status
                body = resp.read(LIMIT + 1)
                if len(body) > LIMIT:
                    conn.close()
                    return {"error": "response too large"}
                if resp.status == 200:
                    try:
                        records, total = decode_response(source, key, body)
                    except BAD_DATA:
                        return {"http": 200, "error": "invalid or unrelated response"}
                    return {"http": 200, "records": records, "total": total}
                if resp.status == 404 and source == "crossref":
                    return {"http": 404}
                result = {"http": resp.status, "error": f"HTTP {resp.status}"}
                if resp.status not in (408, 429, 500, 502, 503, 504):
                    return result
                delay = delay_after(resp.getheader("Retry-After"), attempt)
                if delay > 30 or (attempt == 2 and resp.status == 429):
                    self.paused.add(source)
                    return result
            except (OSError, http.client.HTTPException):
                conn.close()
                event["network_error"] = True
                result = {"error": "network error or timeout"}
            finally:
                event["elapsed_ms"] = round((time.monotonic() - start) * 1000)
            self.next_request[source] = max(
                self.next_request[source], time.monotonic() + delay
            )
        return result
