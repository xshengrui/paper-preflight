"""Conservative markers for double-blind review. Never include matched text."""

from __future__ import annotations

import re
from argparse import Namespace
from urllib.parse import parse_qs, unquote, urlsplit

from . import pdf
from .common import Report, strip_comments

LOCAL = re.compile(
    r"(?:/(?:Users|home)/[^/\s]+/|[A-Z]:[\\/]+Users[\\/]+[^\\/\s]+[\\/])", re.I
)
MAIL = re.compile(r"[\w.+-]+@[\w.-]+\.[a-z]{2,}\b", re.I)
DELIMITERS = "\x60|'\"<>{}[]()\\"
PUNCTUATION = ".,;:!?。，！？；"
BOUNDARY = re.escape(DELIMITERS)
LINK = re.compile(
    r"(?<![\w.@-])(?:https?://)?(?:(?:www\.)?(?:github\.com|gitlab\.com|bitbucket\.org|huggingface\.co|orcid\.org|scholar\.google\.com|openreview\.net(?=(?::\d+)?/profile\b))|[\w-]+\.(?:github|gitlab)\.io)"
    rf"(?::\d+)?(?=[/?#\s{BOUNDARY},;:!。，！？；]|[.](?![\w.-])|$)(?:[/?#][^\s{BOUNDARY}]*)?",
    re.I,
)
INLINE = re.compile(
    r"(?<!\\)\\(?:verb\*?|lstinline(?:\[[^\]\n]*\])?)(?![a-zA-Z])([^\s])([^\n]*?)\1"
)


def owner_of(url: str) -> str:
    parts = urlsplit(
        url if url.lower().startswith(("http://", "https://")) else "//" + url
    )
    host = (parts.hostname or "").casefold()
    if host.endswith((".github.io", ".gitlab.io")):
        return host.split(".")[0]
    host = host.removeprefix("www.")
    if host in ("scholar.google.com", "openreview.net"):
        key = "user" if host == "scholar.google.com" else "id"
        return parse_qs(parts.query).get(key, [""])[0].lstrip("~").casefold()
    segments = parts.path.strip("/").split("/")
    if host == "huggingface.co" and segments[0] in {
        "datasets",
        "spaces",
        "models",
        "collections",
    }:
        segments = segments[1:]
    owner = unquote(segments[0]) if segments else ""
    return owner.casefold().rstrip(".,;:!)。，；！").removesuffix(".git")


ANON = re.compile(
    r"(?:(?:anonymous|anon|anonymi[sz]ed|withheld|redacted)(?:[\s_-]+(?:author(?:s|\(s\))?|submission|for|blind|review|double|peer|affiliation|institution|university))*|paper\s+under\s+double[- ]blind\s+review)[. ]*",
    re.I,
)
TOOL = re.compile(
    r"\b(?:pdftex|luatex|xetex|latex|tex|adobe|acrobat|word|microsoft|libreoffice|matplotlib|inkscape|cairo|quartz|ghostscript|illustrator|reportlab|chromium|skia|xelatex|pdflatex|pandoc|python|apple|pages|keynote|powerpoint|gnuplot|overleaf|macos|google docs|google slides|affinity designer|typst|canva|wkhtmltopdf|weasyprint|apache fop|itext|pdf-lib|mozilla|cairographics|dvipdfmx|xdvipdfmx|mupdf|pymupdf|pdfkit|fpdf|pdfsharp|gnu ghostscript)\b",
    re.I,
)
MARKERS = [
    ("ACK", r"\\(?:section\*?\s*\{\s*acknowledg(?:e)?ments?\s*\}|begin\s*\{acks\})"),
    ("FUNDING", r"\b(?:NSFC\b|Grant\s+No\.|Supported\s+by\b)"),
    ("DRAFT", r"\?\?|\[\?\]|\b(?:TODO|FIXME|XXX)\s*:"),
]


IDENTITY = re.compile(
    r"(?<!\\)\\(author|thanks|icmlauthor|icmlaffiliation|affiliation|institute|address)\b"
    r"(?:\s*\[[^\]]*\])?\s*"
)
VENUE_NAME = (
    r"(?:emnlp|naacl|eacl|coling|aaai|cvpr|iccv|eccv|neurips|nips|icml|iclr|acl)"
)
FINAL = re.compile(r"(?<!\\)\\(?:" + VENUE_NAME + r"finalcopy|aaai)\b")
PACKAGE = re.compile(
    r"(?<!\\)\\(?:usepackage|documentclass)\s*\[([^]]*)\]\s*\{([^{}]+)\}"
)
VENUE = re.compile(
    VENUE_NAME + r"(?:[_-]?\d{4}(?:[_-][a-z0-9]+)?|[_-](?:conference|latex))?", re.I
)
FORMATTING = re.compile(
    r"\\(?:textbf|texttt|textit|textsc|textrm|textsf|emph|bfseries|bf|it|rm|small|large|normalsize|quad|qquad|hfill|centering)\b"
    r"|\\footnotemark\b(?:\s*\[[^]]*\])?|\\[,!;: ]|~"
)


def argument(text: str, start: int) -> tuple[str, int] | None:
    if not text.startswith("{", start):
        return None
    depth = 1
    for token in re.compile(r"\\.|[{}]").finditer(text, start + 1):
        if token[0] == "{":
            depth += 1
        elif token[0] == "}":
            depth -= 1
            if not depth:
                return text[start + 1 : token.start()], token.end()
    return None


def anonymous_mail(mail: str) -> bool:
    local = mail.partition("@")[0].casefold()
    return (
        local == "anon.email"
        or mail.casefold() == "email@anonymous.org"
        or bool(ANON.fullmatch(local))
    )


def identity_status(value: str) -> str:
    # Thanks arguments are inspected independently, even when nested.
    value = re.sub(r"\\thanks\s*\{(?:[^{}]|\{[^{}]*\})*\}", "", value)
    value = MAIL.sub(lambda m: "" if anonymous_mail(m[0]) else m[0], value)
    value = re.sub(r"\banon\.email\b", "", value)
    unknown = False
    for part in re.split(
        r"\\\\(?:\s*\[[^]]*\])?|\\(?:And|AND|and|newline|linebreak)\b", value
    ):
        part = FORMATTING.sub(" ", part)
        # Unknown commands alone cannot be expanded. Do not let them hide
        # ordinary names alongside them. Nested thanks are checked separately.
        if re.search(r"\\[A-Za-z]+", part):
            unknown = True
            part = re.sub(r"\\[A-Za-z]+(?:\s*\[[^]]*\])?(?:\s*\{[^{}]*\})*", " ", part)
        visible = " ".join(part.replace("{", "").replace("}", "").split())
        if visible and not ANON.fullmatch(visible):
            return "FAIL"
    return "SKIP" if unknown else "PASS"


def identities(text: str, emit: Report) -> None:
    for match in FINAL.finditer(text):
        emit(
            "FAIL",
            "BLIND.FINAL",
            "Non-anonymous conference switch",
            text.count("\n", 0, match.start()) + 1,
        )
    for match in PACKAGE.finditer(text):
        if not any(VENUE.fullmatch(name.strip()) for name in match[2].split(",")):
            continue
        options = {x.strip().casefold() for x in match[1].split(",")}
        line = text.count("\n", 0, match.start()) + 1
        explicit = options & {
            "final",
            "accepted",
            "camera-ready",
            "cameraready",
            "camera_ready",
        }
        if explicit or "preprint" in options:
            # NeurIPS preprints display authors. For other templates this
            # option is not consistently defined, so ask for manual review.
            known = explicit or re.search(r"\b(?:neurips|nips)", match[2], re.I)
            emit(
                "FAIL" if known else "WARN",
                "BLIND.FINAL",
                "Non-anonymous conference package option"
                if known
                else "Verify anonymity in preprint mode",
                line,
            )
    for match in IDENTITY.finditer(text):
        line = text.count("\n", 0, match.start()) + 1
        arg = argument(text, match.end())
        if arg and match[1] == "icmlaffiliation":
            next_arg = arg[1]
            while next_arg < len(text) and text[next_arg].isspace():
                next_arg += 1
            arg = argument(text, next_arg) or arg
        status = identity_status(arg[0]) if arg else "SKIP"
        if status == "SKIP":
            emit("SKIP", "BLIND.MACRO", "Unresolved identity macro or argument", line)
        elif status == "FAIL":
            emit(
                "FAIL",
                "BLIND." + match[1].upper(),
                "Explicit identity or acknowledgement",
                line,
            )


def scan(
    text: str,
    emit: Report,
    args: Namespace,
    tex: bool = False,
    metadata: str | None = None,
) -> None:
    if tex:
        # Percent signs inside literal code cannot begin TeX comments. Keep
        # emails, names and URLs visible while masking only reference markers.
        def mask_inline(match: re.Match[str]) -> str:
            return (
                " "
                + match[2]
                .replace("%", "\ue000")
                .replace("??", "  ")
                .replace("[?]", "   ")
                + " "
            )

        text = strip_comments(INLINE.sub(mask_inline, text)).replace("\ue000", "%")
        identities(text, emit)
    known_tool = metadata in (
        "Creator",
        "Producer",
        "xmp:CreatorTool",
        "pdf:Producer",
    ) and bool(TOOL.search(text))
    for n, line in enumerate(text.splitlines(), 1):
        loc = None if metadata else n
        if LOCAL.search(line):
            emit("FAIL", "BLIND.PATH", "Home directory path", loc)
        for mail in MAIL.findall(line):
            if not anonymous_mail(mail):
                emit("FAIL", "BLIND.EMAIL", "Non-anonymous email", loc)
        if not metadata:
            for code, pattern in MARKERS:
                if re.search(pattern, line, re.I):
                    emit("FAIL", "BLIND." + code, "Review submission marker", loc)
        for name in args.deny_name:
            if re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", line, re.I):
                emit("FAIL", "BLIND.NAME", "Denied name", loc)
        for url in LINK.findall(line):
            url = url.rstrip(DELIMITERS + PUNCTUATION + "/")
            if owner_of(url) in args.deny_handle:
                emit("FAIL", "BLIND.HANDLE", "Denied profile or repository owner", loc)
            elif not known_tool and url not in args.allowed:
                emit(
                    "WARN",
                    "BLIND.REPO",
                    "Check profile or repository ownership and anonymity",
                    loc,
                )
    if metadata:
        value = " ".join(text.split())
        if not value or ANON.fullmatch(value) or known_tool or LOCAL.search(value):
            return
        if "\ufffd" in value:
            emit("SKIP", "BLIND.PDF_ENCODING", "Unsupported metadata encoding")
        elif metadata in ("Author", "dc:creator"):
            emit("FAIL", "BLIND.PDF_AUTHOR", "Non-anonymous PDF author")
        elif re.fullmatch(
            r"[^\W\d_]+(?:[ .'-]+[^\W\d_]+){1,3}|[\u3400-\u9fff]{2,4}", value
        ):
            emit(
                "FAIL",
                "BLIND.PDF_PRODUCER"
                if metadata in ("Producer", "pdf:Producer")
                else "BLIND.PDF_CREATOR",
                "Name-like PDF creator or producer. Check manually.",
            )
        else:
            emit("WARN", "BLIND.PDF_TOOL", "Unrecognized PDF creator or producer")


def run(
    data: str | bytes, ext: str, emit: Report, args: Namespace
) -> pdf.ObjectHistory | None:
    objs = None
    before = len(emit.items)
    if isinstance(data, bytes):
        objs = pdf.objects(data, emit, "BLIND")
        if not re.search(rb"/Encrypt\b", data):
            for field, value, origin in pdf.metadata(data, objs, emit):
                start = len(emit.items)
                scan(value, emit, args, metadata=field)
                for item in emit.items[start:]:
                    item["message"] += f" ({origin}, {field})"
    else:
        scan(data, emit, args, tex=ext in (".tex", ".bib", ".sty", ".cls", ".bst"))
    if len(emit.items) == before:
        emit("PASS", "BLIND.CLEAR", "No supported identity or draft markers found")
    return objs
