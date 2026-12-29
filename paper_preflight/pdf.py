"""Inspect visible and supported compressed dictionaries. Never render or execute PDF content."""

from __future__ import annotations

import re
from typing import Iterator
from xml.etree import ElementTree as ET

from .common import Report
from .pdf_lex import indirect_objects, tokens
from .pdf_streams import FLATE, OBJSTM, BudgetExceeded, DecodeBudget, unpack

REF = rb"(\d+)\s+(\d+)\s+R\b"


XMP = re.compile(rb"/(?:Type\s*/Metadata|Subtype\s*/XML)\b")


ObjectKey = tuple[bytes, bytes]


class ObjectHistory(dict[ObjectKey, list[bytes]]):
    """Share decoded bytes and diagnostics between blind and figs in check."""

    def __init__(self) -> None:
        super().__init__()
        self.budget = DecodeBudget()
        self.skips: dict[str, str] = {}

    def report(self, emit: Report, module: str) -> None:
        for rule, reason in self.skips.items():
            emit("SKIP", module + "." + rule, reason)


def structural_tokens(header: bytes) -> bytes:
    """Hide literals, hex strings and comments from dictionary-key checks."""
    return b" ".join(
        b"_"
        if t.value.startswith(b"(") or (t.value.startswith(b"<") and t.value != b"<<")
        else t.value
        for t in tokens(header)
    )


def objects(data: bytes, emit: Report, module: str) -> ObjectHistory:
    if not data.startswith(b"%PDF-"):
        raise ValueError("Missing PDF signature")
    result = ObjectHistory()
    if re.search(rb"/Encrypt\b", data):
        result.skips["PDF_ENCRYPTED"] = (
            "Encrypted PDF. Protected XMP and resources were not scanned."
        )
        if OBJSTM.search(data):
            result.skips["PDF_COMPRESSED"] = (
                "Encrypted object streams were not decoded."
            )
        result.report(emit, module)
        return result
    for item in indirect_objects(data):
        result.setdefault(item.key, []).append(item.header)
        if b"/ObjStm" not in item.header:
            continue
        header = structural_tokens(item.header)
        if not OBJSTM.search(header):
            continue
        try:
            dictionaries = unpack(header, item.stream, result.budget)
        except ValueError as exc:
            result.skips.setdefault("PDF_COMPRESSED", f"Object stream skipped. {exc}")
            continue
        for number, fragment in dictionaries.items():
            result.setdefault((number, b"0"), []).append(fragment)
    if any(len(headers) > 1 for headers in result.values()):
        result.skips["PDF_REVISIONS"] = (
            "Repeated PDF object IDs. Accessible versions retained, active revision unknown."
        )
    result.report(emit, module)
    return result


def literal(value: bytes) -> str:
    if value.startswith(b"<"):
        raw = bytes.fromhex(value[1:-1].decode("ascii"))
    else:

        def unescape(m: re.Match[bytes]) -> bytes:
            token = m[1]
            if token.isdigit():
                return bytes([int(token, 8) % 256])
            return {b"n": b"\n", b"r": b"\r", b"t": b"\t"}.get(token, token)

        raw = re.sub(rb"\\([0-7]{1,3}|.)", unescape, value[1:-1])
    if raw.startswith((b"\xfe\xff", b"\xff\xfe")):
        return raw.decode("utf-16")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("latin-1")


def visible_info(
    data: bytes, objects: ObjectHistory
) -> Iterator[tuple[ObjectKey | None, bytes, str]]:
    """Follow provenance for messages, but inspect every visible dictionary."""
    refs = re.findall(rb"/Info\s+" + REF, data)
    embedded = {
        ref
        for versions in objects.values()
        for obj in versions
        for ref in re.findall(rb"/PTEX\.InfoDict\s+" + REF, obj)
    }
    for key, versions in objects.items():
        for obj in versions:
            if key in embedded or b"/PTEX.InfoDict" in obj:
                origin = "embedded /PTEX.InfoDict"
            elif refs and key == refs[-1]:
                origin = "trailer /Info"
            else:
                origin = "visible or embedded dictionary"
            yield key, obj, f"{origin} object {key[0].decode()} {key[1].decode()}"
    # Direct Info dictionaries can also occur between incremental updates.
    if re.search(rb"/Info\s*<<", data):
        offset = 0
        for item in indirect_objects(data):
            gap = data[offset : item.start]
            if b"/Info" in gap:
                yield None, gap, "direct /Info"
            offset = item.end
        yield None, data[offset:], "direct /Info"
    elif not objects and not refs:
        yield None, data, "standalone metadata"


def info_fields(
    info: bytes,
    objects: ObjectHistory,
    emit: Report,
    resolved: set[tuple[bytes, ObjectKey]],
) -> Iterator[tuple[str, str]]:
    fields = iter(tokens(info))
    for token in fields:
        if token.value not in (b"/Creator", b"/Author", b"/Producer"):
            continue
        entry = next(fields, None)
        candidates = [entry.value] if entry else []
        if entry and entry.value.isdigit():
            ref = re.compile(REF).match(info, entry.start)
            if ref:
                key = (ref[1], ref[2])
                # Multiple revisions can point to the same string history.
                if (token.value, key) in resolved:
                    continue
                resolved.add((token.value, key))
                candidates = [
                    first.value
                    for target in objects.get(key, [])
                    if (first := next(tokens(target), None)) is not None
                ]
        for candidate in candidates or [b""]:
            if candidate.startswith(b"<<") or not candidate.startswith((b"(", b"<")):
                emit("SKIP", "BLIND.PDF_ENCODING", "Unsupported metadata value")
                continue
            try:
                value = literal(candidate)
            except ValueError:
                emit("SKIP", "BLIND.PDF_ENCODING", "Unsupported metadata encoding")
                continue
            yield token.value[1:].decode(), value


def metadata(
    data: bytes, objects: ObjectHistory, emit: Report
) -> Iterator[tuple[str, str, str]]:
    before = len(emit.items)
    found = False
    resolved: set[tuple[bytes, ObjectKey]] = set()
    seen: set[tuple[ObjectKey, str, str]] = set()
    for key, info, origin in visible_info(data, objects):
        for field, value in info_fields(info, objects, emit, resolved):
            # A producer may leave both compressed and direct copies.
            if key is not None and len(objects[key]) > 1:
                if (key, field, value) in seen:
                    continue
                seen.add((key, field, value))
            found = True
            yield field, value, origin
    for packet in xmp_packets(data, emit, objects.budget):
        for field, value in xmp_fields(packet, emit):
            found = True
            yield field, value, "XMP"
    if (
        not found
        and len(emit.items) == before
        and "PDF_COMPRESSED" not in objects.skips
    ):
        emit(
            "SKIP", "BLIND.PDF_METADATA", "Missing or unsupported plain Info/XMP fields"
        )


def xmp_packets(data: bytes, emit: Report, budget: DecodeBudget) -> Iterator[bytes]:
    """Use a cumulative budget. Never flush a decoder after reaching the cap."""
    offset = 0
    for obj in indirect_objects(data):
        yield from loose_xml(data[offset : obj.start])
        offset = obj.end
        header = obj.header
        packet = obj.stream
        if not XMP.search(header):
            if packet is not None and b"/Filter" not in header:
                yield from loose_xml(packet)
            continue
        if packet is None:
            emit(
                "SKIP",
                "BLIND.XMP_STREAM",
                "Missing or unsupported XMP stream delimiter",
            )
            continue
        compressed = bool(re.search(rb"/Filter\b", header))
        if compressed and (not FLATE.search(header) or b"/DecodeParms" in header):
            emit(
                "SKIP",
                "BLIND.XMP_FILTER",
                "Unsupported compression or protected XMP. Stream not scanned.",
            )
            continue
        try:
            yield budget.decode(packet, compressed)
        except BudgetExceeded as exc:
            emit("SKIP", "BLIND.XMP_LIMIT", str(exc))
            return
        except ValueError:
            emit("SKIP", "BLIND.XMP_DECODE", "Compressed XMP could not be decoded")
    yield from loose_xml(data[offset:])


DC = "http://purl.org/dc/elements/1.1/"
RDF = "http://www.w3.org/1999/02/22-rdf-syntax-ns#"
XAP = "http://ns.adobe.com/xap/1.0/"
PDF_NS = "http://ns.adobe.com/pdf/1.3/"
FIELDS = {
    f"{{{DC}}}creator": "dc:creator",
    f"{{{XAP}}}CreatorTool": "xmp:CreatorTool",
    f"{{{PDF_NS}}}Producer": "pdf:Producer",
}
LI = f"{{{RDF}}}li"


def loose_xml(data: bytes) -> Iterator[bytes]:
    """Accept standalone XML fragments outside indirect objects."""
    marker = re.search(
        rb"<(?:\?xpacket\b|\?xml\b|[\w.-]+:(?:creator|Producer|CreatorTool|xmpmeta|RDF)\b)",
        data,
    )
    if marker:
        yield data[marker.start() : data.rfind(b">") + 1]


def parse_xmp(packet: bytes) -> ET.Element:
    # PDF stream delimiters are byte-oriented. Decode UTF-16 first so that
    # removing a packet wrapper never strips half of a code unit.
    converted = True
    if packet.startswith((b"\xff\xfe", b"\xfe\xff")):
        packet = packet.decode("utf-16").encode("utf-8")
    elif re.match(rb"(?:[\r\n\t ]\x00)*<\x00", packet):
        packet = packet.decode("utf-16-le").encode("utf-8")
    elif re.match(rb"(?:\x00[\r\n\t ])*\x00<", packet):
        packet = packet.decode("utf-16-be").encode("utf-8")
    else:
        converted = False
    if b"<!DOCTYPE" in packet.upper() or b"<!ENTITY" in packet.upper():
        raise ValueError("XML declarations with entities are unsupported")
    packet = packet.removeprefix(b"\xef\xbb\xbf").strip()
    packet = re.sub(rb"^<\?xpacket\b.*?\?>\s*", b"", packet, count=1, flags=re.S)
    packet = re.sub(rb"<\?xpacket\b[^?]*\?>$", b"", packet)
    # Legacy standalone fields can lack the enclosing RDF namespace context.
    # Never override a namespace declaration in an actual XML document.
    if (
        packet.startswith((b"<dc:creator>", b"<xmp:CreatorTool>", b"<pdf:Producer>"))
        and b"xmlns" not in packet
    ):
        context = f'<fields xmlns:dc="{DC}" xmlns:rdf="{RDF}" xmlns:xmp="{XAP}" xmlns:pdf="{PDF_NS}">'
        packet = context.encode() + packet + b"</fields>"
    return ET.fromstring(packet.decode("utf-8") if converted else packet)


def xmp_fields(data: bytes, emit: Report) -> Iterator[tuple[str, str]]:
    try:
        root = parse_xmp(data)
    except (ET.ParseError, ValueError, LookupError):
        emit(
            "SKIP",
            "BLIND.XMP_XML",
            "XMP XML could not be parsed. Review metadata manually.",
        )
        return
    for node in root.iter():
        for key, value in node.attrib.items():
            if key in FIELDS:
                yield FIELDS[key], value
        if node.tag in FIELDS:
            # Keep anonymous and named contributors separate in RDF sequences.
            values = list(node.iter(LI)) or [node]
            for value_node in values:
                yield FIELDS[node.tag], "".join(value_node.itertext())
