"""Measure declared raster dimensions and inspect visible document resources."""

from __future__ import annotations

import re
import struct
from argparse import Namespace
from xml.etree import ElementTree as ET

from . import pdf
from .common import Report


def png(data: bytes) -> tuple[int, int, list[float] | None]:
    if data[:8] != b"\x89PNG\r\n\x1a\n" or data[8:16] != b"\0\0\0\rIHDR":
        raise ValueError("Invalid PNG header")
    width, height = struct.unpack_from(">II", data, 16)
    density = None
    pos = 8
    while pos + 12 <= len(data):
        size, tag = struct.unpack_from(">I4s", data, pos)
        end = pos + 12 + size
        if end > len(data):
            raise ValueError("Truncated PNG chunk")
        if tag == b"pHYs" and size == 9:
            x, y, unit = struct.unpack_from(">IIB", data, pos + 8)
            if unit == 1:
                density = [round(v * 0.0254, 2) for v in (x, y)]
        if tag == b"IEND":
            return width, height, density
        pos = end
    raise ValueError("Incomplete PNG")


def jpeg(data: bytes) -> tuple[int, int, list[float] | None] | None:
    if not data.startswith(b"\xff\xd8"):
        raise ValueError("Invalid JPEG signature")
    pos = 2
    density = None
    while pos < len(data) and data[pos] == 255:
        while pos < len(data) and data[pos] == 255:
            pos += 1
        if pos >= len(data) or data[pos] in (0xD9, 0xDA):
            break
        tag = data[pos]
        pos += 1
        size = struct.unpack_from(">H", data, pos)[0]
        if size < 2 or pos + size > len(data):
            raise ValueError("Truncated JPEG segment")
        segment = data[pos + 2 : pos + size]
        pos += size
        if tag == 224 and segment.startswith(b"JFIF\0"):
            unit, x, y = struct.unpack_from(">BHH", segment, 7)
            if unit in (1, 2):
                density = [v * (2.54 if unit == 2 else 1) for v in (x, y)]
        if tag in (192, 194):
            height, width = struct.unpack_from(">HH", segment, 1)
            return width, height, density
        if tag in (193, 195, 197, 198, 199, 201, 202, 203, 205, 206, 207):
            return None
    raise ValueError("Missing JPEG frame")


def svg(data: bytes, emit: Report) -> None:
    if b"<!ENTITY" in data.upper():
        emit("SKIP", "FIG.SVG_ENTITY", "Entity declarations unsupported")
        return
    root = ET.fromstring(data)
    if root.tag.split("}")[-1] != "svg":
        raise ValueError("Expected SVG")
    count = 0
    for element in root.iter():
        if element.tag.split("}")[-1] != "image":
            continue
        count += 1
        href = element.get(
            "href", element.get("{http://www.w3.org/1999/xlink}href", "")
        ).lower()
        if re.match(
            r"data:image/(?:png|jpeg|jpg|gif|webp|bmp|tiff)[;,]", href
        ) or re.search(r"\.(?:png|jpe?g|gif|webp|bmp|tiff?)(?:[?#]|$)", href):
            emit("WARN", "FIG.SVG_RASTER", "Raster image in SVG; check intended use")
        else:
            emit(
                "SKIP",
                "FIG.SVG_LINK",
                "Image type unknown or non-raster. No links fetched.",
            )
    if not count:
        emit("PASS", "FIG.SVG_CLEAR", "No SVG image elements")


BOX = rb"/MediaBox\s*\[\s*" + rb"\s+".join([rb"([-+.\d]+)"] * 4) + rb"\s*\]"


def inspect_pdf(
    data: bytes, emit: Report, args: Namespace, history: pdf.ObjectHistory | None = None
) -> None:
    # Avoid counting superseded pages and font descriptors twice. This is
    # a visible-object estimate, not a reconstruction of the active xref.
    if history is None:
        history = pdf.objects(data, emit, "FIG")
    else:
        history.report(emit, "FIG")
    objs = {
        key: pdf.structural_tokens(versions[-1]) for key, versions in history.items()
    }
    if not objs:
        emit("SKIP", "FIG.PDF_OBJECTS", "No accessible PDF dictionaries")
        return
    pages = [obj for obj in objs.values() if re.search(rb"/Type\s*/Page\b", obj)]
    images = [obj for obj in objs.values() if re.search(rb"/Subtype\s*/Image\b", obj)]
    type3 = {
        key for key, obj in objs.items() if re.search(rb"/Subtype\s*/Type3\b", obj)
    }
    if type3:
        emit(
            "WARN",
            "FIG.PDF_TYPE3_FONT",
            f"{len(type3)} visible Type 3 font objects. Check venue requirements for bitmap glyphs. In Matplotlib set pdf.fonttype=42 and ps.fonttype=42.",
            count=len(type3),
        )
    # Type 3 glyphs are PDF drawing programs. They do not require FontFile.
    descriptors: set[tuple[bytes, bytes]] = set()
    type3_refs: set[tuple[bytes, bytes]] = set()
    for key, obj in objs.items():
        target = type3_refs if key in type3 else descriptors
        target.update(re.findall(rb"/FontDescriptor\s+" + pdf.REF, obj))
    seen = len(type3)
    for key, obj in objs.items():
        if key in type3 or (key in type3_refs and key not in descriptors):
            continue
        if key in descriptors or re.search(rb"/Type\s*/FontDescriptor\b", obj):
            seen += 1
            if not re.search(rb"/FontFile[23]?\b", obj):
                emit(
                    "WARN",
                    "FIG.PDF_FONT",
                    "FontDescriptor lacks FontFile, FontFile2 or FontFile3",
                )
            else:
                emit("PASS", "FIG.PDF_FONT_FILE", "Font file key present")
        elif re.search(rb"/FontDescriptor\s*<<", obj):
            inline = re.search(rb"/FontDescriptor\s*<<(.*?)>>", obj, re.S)
            if not inline or b"<<" in inline[1]:
                emit("SKIP", "FIG.PDF_FONT_INLINE", "Nested or truncated descriptor")
            elif not re.search(rb"/FontFile[23]?\b", inline[1]):
                seen += 1
                emit("WARN", "FIG.PDF_FONT", "Inline descriptor lacks a font file key")
            else:
                seen += 1
                emit("PASS", "FIG.PDF_FONT_FILE", "Inline font file key present")
    if not seen or descriptors - objs.keys():
        emit(
            "SKIP",
            "FIG.PDF_FONTS",
            "Missing or inaccessible descriptors. Outlines not inspected.",
        )
    if not images:
        emit("SKIP", "FIG.PDF_NO_IMAGE", "No visible image objects to measure")
        return
    box = re.search(BOX, pages[0]) if len(pages) == 1 else None
    for obj in images:
        w, h = (
            re.search(rb"/" + key + rb"\s+(\d+)\b(?!\s+\d+\s+R)", obj)
            for key in (b"Width", b"Height")
        )
        if not box or not w or not h or re.search(rb"/(?:UserUnit|Rotate)\b", data):
            emit(
                "SKIP",
                "FIG.PDF_SCALE",
                "Image present; requires one page, direct MediaBox and dimensions",
            )
            continue
        x, y, right, top = map(float, box.groups())
        width, height = (right - x) / 72, (top - y) / 72
        if min(width, height, int(w[1]), int(h[1])) <= 0:
            raise ValueError("Invalid page or image dimensions")
        dx, dy = int(w[1]) / width, int(h[1]) / height
        emit(
            "WARN" if min(dx, dy) < args.min_dpi else "PASS",
            "FIG.PDF_IMAGE",
            f"{int(w[1])}×{int(h[1])} px; {dx:.1f}×{dy:.1f} DPI if stretched to MediaBox. Placement unknown.",
            page_dpi=[round(dx, 3), round(dy, 3)],
            pixel_size=[int(w[1]), int(h[1])],
        )


def run(
    data: bytes,
    ext: str,
    emit: Report,
    args: Namespace,
    history: pdf.ObjectHistory | None = None,
) -> None:
    if ext == ".svg":
        svg(data, emit)
    elif ext == ".pdf":
        inspect_pdf(data, emit, args, history)
    else:
        result = png(data) if ext == ".png" else jpeg(data)
        if not result:
            emit("SKIP", "FIG.JPEG_FRAME", "Only baseline/progressive JPEG supported")
            return
        w, h, density = result
        if min(w, h) <= 0:
            raise ValueError("Invalid image dimensions")
        dpi = w / args.column_width_in
        emit(
            "FAIL" if dpi < args.min_dpi else "PASS",
            "FIG.DPI",
            f"{w}×{h} px at {args.column_width_in:g} in = {dpi:.2f} DPI (minimum {args.min_dpi:g})",
            width=w,
            height=h,
            dpi=round(dpi, 4),
            density_tag=density,
        )
