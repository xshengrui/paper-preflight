"""Read visible PDF object boundaries without interpreting page commands."""

from __future__ import annotations

import re
from typing import Iterator, NamedTuple

TOKEN = re.compile(rb"%[^\r\n]*|<<|>>|<[^>]*>|[()]|/?[^\s()<>\[\]{}/%]+|[^\s]")
PAREN = re.compile(rb"\\.|[()]", re.DOTALL)
STREAM_EOL = re.compile(rb"[ \t]*(?:\r\n?|\n)")
INDIRECT = re.compile(rb"(?:\s|%[^\r\n]*)+\d+(?:\s|%[^\r\n]*)+R\b")
STREAM_END = re.compile(rb"endstream\b\s*endobj\b")


class Token(NamedTuple):
    value: bytes
    start: int
    end: int


class PdfObject(NamedTuple):
    key: tuple[bytes, bytes]
    start: int
    end: int
    header: bytes
    stream: bytes | None


def tokens(data: bytes, offset: int = 0) -> Iterator[Token]:
    """Yield each literal, including nested or escaped parentheses, as one token."""
    while match := TOKEN.search(data, offset):
        offset = match.end()
        if match[0].startswith(b"%"):
            continue
        if match[0] == b"(":
            depth = 1
            for part in PAREN.finditer(data, offset):
                if part[0] == b"(":
                    depth += 1
                elif part[0] == b")":
                    depth -= 1
                    if not depth:
                        offset = part.end()
                        break
            else:
                raise ValueError("Unterminated PDF literal")
        yield Token(data[match.start() : offset], match.start(), offset)


def next_start(data: bytes, offset: int) -> tuple[Token, Token, Token] | None:
    """Look for an indirect object header outside trailer dictionaries."""
    numbers: list[Token] = []
    depth = 0
    for token in tokens(data, offset):
        if token.value == b"<<":
            depth += 1
        elif token.value == b">>":
            depth -= 1
        if not depth and token.value.isdigit():
            numbers = numbers[-1:] + [token]
        elif not depth and token.value == b"obj" and len(numbers) == 2:
            return numbers[0], numbers[1], token
        else:
            numbers.clear()
    return None


def stream_bounds(data: bytes, start: int, length: int | None) -> tuple[int, int, int]:
    """Return payload start, exclusive payload end and object end, skipping opaque bytes."""
    begin = STREAM_EOL.match(data, start)
    if not begin:
        raise ValueError("Unsupported PDF stream delimiter")
    payload = begin.end()
    # An indirect Length needs the endstream/endobj pair as a fallback.
    if length is not None and payload + length <= len(data):
        boundary = payload + length
        eol = STREAM_EOL.match(data, boundary)
        marker = STREAM_END.match(data, eol.end() if eol else boundary)
        if marker:
            return payload, boundary, marker.end()
    marker = STREAM_END.search(data, payload)
    if not marker:
        raise ValueError("Truncated PDF stream")
    stop = marker.start()
    if data[stop - 2 : stop] == b"\r\n":
        stop -= 2
    elif data[stop - 1 : stop] in (b"\r", b"\n"):
        stop -= 1
    return payload, max(stop, payload), marker.end()


def indirect_objects(data: bytes) -> Iterator[PdfObject]:
    """Only top-level keywords can terminate an object or start a byte stream."""
    offset = 0
    while heading := next_start(data, offset):
        number, generation, keyword = heading
        key = (number.value, generation.value)
        start = keyword.end
        depth = 0
        previous = b""
        length = None
        for token in tokens(data, start):
            word = token.value
            if word == b"<<":
                depth += 1
            elif word == b">>":
                depth -= 1
            elif (
                depth == 1
                and previous == b"/Length"
                and word.isdigit()
                and len(word) <= 18
            ):
                length = None if INDIRECT.match(data, token.end) else int(word)
            elif depth == 0 and word == b"endobj":
                offset = token.end
                yield PdfObject(
                    key, number.start, offset, data[start : token.start], None
                )
                break
            elif depth == 0 and previous == b">>" and word == b"stream":
                begin, stop, offset = stream_bounds(data, token.end, length)
                yield PdfObject(
                    key,
                    number.start,
                    offset,
                    data[start : token.start],
                    data[begin:stop],
                )
                break
            previous = word
        else:
            raise ValueError("Unterminated PDF object")
