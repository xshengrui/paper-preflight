"""Optional maintainer artwork generator. Requires Pillow and two TTF files."""

import math
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
canvas = Image.new("RGB", (1600, 872), "#F4F7FA")
d = ImageDraw.Draw(canvas)
ink = "#132D44"
muted = "#455F73"
teal = "#006B62"
blue = "#255A97"
white = "#FFFFFF"


def label(x, y, text, size=28, bold=False, color=ink, limit=1480):
    font = ImageFont.truetype(sys.argv[2 if bold else 1], size)
    assert d.textlength(text, font=font) <= min(limit, 1590 - x), text
    d.text((x, y), text, font=font, fill=color, anchor="lt")


def box(x, y, w, h, fill):
    d.rounded_rectangle((x, y, x + w, y + h), radius=20, fill=fill)


def arrow(x, y, x2):
    d.line((x, y, x2, y), fill=muted, width=4)
    d.polygon([(x2, y), (x2 - 14, y - 9), (x2 - 14, y + 9)], fill=muted)


label(62, 48, "Paper Preflight", 54, True)
label(
    64, 125, "One local command checks the files you plan to submit.", 32, color=muted
)
box(62, 241, 334, 378, ink)
label(90, 278, "01   /   INPUT", 23, True, "#A9D5EA")
label(90, 348, "check", 44, True, white)
for i, text in enumerate(["TeX and BibTeX", "Project text", "PDF, SVG, PNG, JPG"]):
    label(90, 432 + i * 48, text, 26, color=white, limit=290)
arrow(399, 430, 465)
for i, (name, desc) in enumerate(
    [
        ("blind", "Identity, PDF metadata, drafts"),
        ("tables", "Means and marked ranks"),
        ("figs", "DPI, PDF images and fonts"),
        ("cite", "Identifiers and snapshots"),
    ]
):
    y = 208 + i * 116
    box(473, y, 626, 98, white)
    label(501, y + 32, name, 33, True, teal, 125)
    label(645, y + 36, desc, 28, color=ink, limit=437)
arrow(1102, 430, 1166)
box(1174, 241, 365, 378, "#DEEBFA")
label(1201, 278, "02   /   REPORT", 23, True, blue)
label(1201, 348, "Results", 42, True, ink)
for i, text in enumerate(
    ["Text, JSON or Markdown", "Quiet or redacted output", "CI exit codes  0 / 1 / 2"]
):
    label(1201, 432 + i * 48, text, 26, color=ink, limit=318)
box(62, 711, 1477, 110, "#DCEFEA")
label(92, 752, "Offline by default", 29, True, teal)
label(
    398,
    754,
    "Use --online with check or cite for public data only. Title search is a separate opt-in.",
    27,
    color=ink,
    limit=1124,
)
canvas.save(ROOT / "assets/architecture.png")

if "--architecture-only" in sys.argv[3:]:
    raise SystemExit(0)

plot = Image.new("RGB", (1200, 480), "white")
g = ImageDraw.Draw(plot)
for offset, color in [(0, teal), (45, blue)]:
    pts = [
        (x, round(270 + 95 * math.sin((x + offset) / 126) + offset - 0.1 * x))
        for x in range(65, 1150)
    ]
    g.line(pts, fill=color, width=7)
    for x, y in pts[::90]:
        g.ellipse((x - 8, y - 8, x + 8, y + 8), fill=color)
g.line((48, 42, 48, 433, 1150, 433), fill=ink, width=4)
plot.save(ROOT / "benchmark/plot.png", dpi=(72, 72))
plot.resize((600, 240)).save(
    ROOT / "benchmark/preview.jpg", dpi=(600, 600), progressive=True
)
plot.save(
    ROOT / "benchmark/page.pdf",
    resolution=240,
    author="Anonymous",
    creator="Matplotlib",
    title="Synthetic curves",
)
