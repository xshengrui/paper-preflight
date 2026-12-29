"""Bounded PDF stream decoding and ISO 32000-1 §7.5.7 dictionary extraction."""

from __future__ import annotations

import re
import zlib

from .pdf_lex import tokens

MAX_BYTES = 4 * 1024 * 1024
MAX_OBJECTS = 10_000
OBJSTM = re.compile(rb"/Type\s*/ObjStm\b")
FLATE = re.compile(rb"/Filter\s*(?:/FlateDecode(?=\s|/|>)|\[\s*/FlateDecode\s*\])")


class BudgetExceeded(ValueError):
    pass


class DecodeBudget:
    """One budget per PDF, shared by object dictionaries and XMP packets."""

    def __init__(self) -> None:
        self.remaining = MAX_BYTES

    def decode(self, packet: bytes, compressed: bool) -> bytes:
        if not self.remaining:
            raise BudgetExceeded("4 MiB PDF decode budget exhausted")
        if compressed:
            decoder = zlib.decompressobj()
            try:
                packet = decoder.decompress(packet, self.remaining + 1)
            except zlib.error as exc:
                # The amount decoded before a checksum error is unavailable.
                self.remaining = 0
                raise ValueError("Invalid FlateDecode data") from exc
        self.remaining -= len(packet)
        if self.remaining < 0:
            self.remaining = 0
            raise BudgetExceeded("4 MiB PDF decode budget exceeded")
        if compressed and (not decoder.eof or decoder.unused_data.strip()):
            raise ValueError("Incomplete or trailing FlateDecode data")
        return packet


def direct_integer(header: bytes, name: bytes) -> int:
    matches = re.findall(
        rb"/" + name + rb"\s+(\d{1,10})(?=\s|/|>)(?!\s+\d+\s+R\b)", header
    )
    if len(matches) != 1:
        raise ValueError("Missing or invalid direct /" + name.decode("ascii"))
    return int(matches[0])


def dictionary_fragment(fragment: bytes) -> bool:
    """Allow nested dictionaries but no trailing objects or stream bodies."""
    stream = tokens(fragment)
    first = next(stream, None)
    if first is None:
        raise ValueError("Empty compressed object")
    if first.value != b"<<":
        return False
    depth = 1
    for token in stream:
        if token.value == b"<<":
            depth += 1
        elif token.value == b">>":
            depth -= 1
            if not depth:
                if next(stream, None) is None:
                    return True
                break
    raise ValueError("Malformed compressed dictionary")


def unpack(
    header: bytes, stream: bytes | None, budget: DecodeBudget
) -> dict[bytes, bytes]:
    """Validate the complete object index before exposing any dictionaries."""
    if (
        stream is None
        or not FLATE.search(header)
        or b"/DecodeParms" in header
        or header.count(b"/Filter") != 1
    ):
        raise ValueError("Expected one FlateDecode stream without DecodeParms")
    count = direct_integer(header, b"N")
    first = direct_integer(header, b"First")
    if not 1 <= count <= MAX_OBJECTS or not 0 < first <= MAX_BYTES:
        raise ValueError("Object count or First outside supported bounds")
    decoded = budget.decode(stream, True)
    if first >= len(decoded):
        raise ValueError("First outside decoded stream")
    fields = decoded[:first].split(None, 2 * count)
    if len(fields) != 2 * count or any(len(f) > 10 or not f.isdigit() for f in fields):
        raise ValueError("Invalid object index")
    numbers = [int(n) for n in fields[::2]]
    offsets = [int(n) for n in fields[1::2]] + [len(decoded) - first]
    if (
        0 in numbers
        or len(set(numbers)) != count
        or offsets[0] != 0
        or any(a >= b for a, b in zip(offsets, offsets[1:]))
    ):
        raise ValueError("Invalid object number or non-increasing offset")
    result = {}
    for number, start, end in zip(numbers, offsets, offsets[1:]):
        fragment = decoded[first + start : first + end].strip()
        if dictionary_fragment(fragment):
            result[str(number).encode("ascii")] = fragment
    return result
