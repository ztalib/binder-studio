"""Generate the README's exact architecture diagram; no external drawing dependencies."""

from pathlib import Path
from html import escape

root = Path(__file__).resolve().parents[1]
# Each section contains a title followed by one line per body line.
copy = {}
section = None
for line in (root / "docs/assets/agent-loop-text.md").read_text().splitlines():
    if line.startswith("## "):
        section = line[3:]
        copy[section] = []
    elif section and line.strip():
        copy[section].append(line)

parts = [
    """<svg xmlns="http://www.w3.org/2000/svg" width="1440" height="1190" viewBox="0 0 1440 1190" role="img" aria-labelledby="title desc">
<title id="title">Binder Studio: an evidence-driven agent loop</title><desc id="desc">A researcher approves a plan proposed and audited by an AI adviser. The campaign engine runs NVIDIA RFdiffusion, local ProteinMPNN and Boltz, records results and returns them for review. AlphaFold 3 is optional and separately enabled.</desc>
<defs><marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="8" markerHeight="8" orient="auto-start-reverse"><path d="M0 0L10 5L0 10Z" fill="#64818a"/></marker></defs>
<rect width="1440" height="1190" rx="22" fill="#f5f8fa"/>
<style>text {font-family:Arial,Helvetica,sans-serif;fill:#17343e} .title{font-size:38px;font-weight:700}.sub{font-size:19px;fill:#536c75}.head{font-size:23px;font-weight:700}.body{font-size:18px;fill:#385660}.small{font-size:16px;fill:#536c75}.label{font-size:16px;font-weight:700;letter-spacing:1px;fill:#147d84}</style>


"""
]


def text(x, y, s, cls="body"):
    parts.append(f'<text x="{x}" y="{y}" class="{cls}">{escape(s)}</text>')


def box(x, y, w, h, title, lines, fill="#fff", stroke="#ccdade"):
    parts.append(
        f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="16" fill="{fill}" stroke="{stroke}" stroke-width="2"/>'
    )
    text(x + 24, y + 38, title, "head")
    for i, line in enumerate(lines):
        text(x + 24, y + 70 + i * 27, line)


def arrow(d, dash=False):
    import re

    tokens = re.findall(r"[MHV]|-?\d+", d)
    i = 0
    points = []
    x = y = 0
    while i < len(tokens):
        op = tokens[i]
        i += 1
        if op == "M":
            x, y = int(tokens[i]), int(tokens[i + 1])
            i += 2
        elif op == "H":
            x = int(tokens[i])
            i += 1
        elif op == "V":
            y = int(tokens[i])
            i += 1
        points.append((x, y))
    for a, b in zip(points, points[1:]):
        # Explicit rectangles/polygons render in both browsers and ImageMagick.
        if a[1] == b[1]:
            xx, yy, w, h = min(a[0], b[0]), a[1] - 1.5, abs(b[0] - a[0]), 3
        else:
            xx, yy, w, h = a[0] - 1.5, min(a[1], b[1]), 3, abs(b[1] - a[1])
        if dash:
            length = max(w, h)
            for n in range(0, int(length), 12):
                sx, sy = xx + n if w > h else xx, yy + n if h > w else yy
                sw, sh = (
                    min(7, length - n) if w > h else w,
                    min(7, length - n) if h > w else h,
                )
                parts.append(
                    f'<rect x="{sx}" y="{sy}" width="{sw}" height="{sh}" fill="#64818a"/>'
                )
        else:
            parts.append(
                f'<rect x="{xx}" y="{yy}" width="{w}" height="{h}" fill="#64818a"/>'
            )
    a, b = points[-2:]
    dx = (b[0] > a[0]) - (b[0] < a[0])
    dy = (b[1] > a[1]) - (b[1] < a[1])
    pts = [
        b,
        (b[0] - 12 * dx + 5 * dy, b[1] - 12 * dy - 5 * dx),
        (b[0] - 12 * dx - 5 * dy, b[1] - 12 * dy + 5 * dx),
    ]
    parts.append(
        '<polygon points="'
        + " ".join(f"{x},{y}" for x, y in pts)
        + '" fill="#64818a"/>'
    )


text(64, 70, copy["eyebrow"][0], "label")
text(64, 122, copy["title"][0], "title")
text(64, 160, copy["subtitle"][0], "sub")

box(
    64,
    205,
    390,
    145,
    copy["researcher"][0],
    copy["researcher"][1:],
)
box(
    528,
    205,
    848,
    145,
    copy["adviser"][0],
    copy["adviser"][1:],
    "#f1edfc",
    "#c9bceb",
)
arrow("M454 255H528")
text(465, 242, copy["ask"][0], "small")
arrow("M528 315H454")
text(460, 340, copy["plan"][0], "small")
box(
    298,
    415,
    844,
    142,
    copy["engine"][0],
    copy["engine"][1:],
    "#e4f4f3",
    "#77b9b6",
)
arrow("M260 350V386H540V415")
text(274, 380, copy["approval"][0], "small")
arrow("M1142 1060H1408V390H952V350")
# Main tools, kept at four across.
box(
    64,
    640,
    290,
    130,
    copy["rfdiffusion"][0],
    copy["rfdiffusion"][1:],
)
box(
    390,
    640,
    290,
    130,
    copy["proteinmpnn"][0],
    copy["proteinmpnn"][1:],
)
box(
    716,
    640,
    334,
    130,
    copy["boltz"][0],
    copy["boltz"][1:],
)
arrow("M720 557V603H209V640")
text(322, 592, copy["execution"][0], "small")
arrow("M354 705H390")
arrow("M680 705H716")
box(
    1086,
    640,
    290,
    130,
    copy["af3"][0],
    copy["af3"][1:],
    "#fbf5e6",
    "#dbbd75",
)
arrow("M1050 705H1086", True)
box(
    64,
    830,
    614,
    137,
    copy["assessment"][0],
    copy["assessment"][1:],
)
arrow("M883 770V800H371V830")
box(
    744,
    830,
    632,
    137,
    copy["evidence"][0],
    copy["evidence"][1:],
)
arrow("M678 900H744")
arrow("M1231 770V830", True)
box(
    298,
    1004,
    844,
    112,
    copy["review"][0],
    copy["review"][1:],
    "#f1edfc",
    "#c9bceb",
)
arrow("M1060 967V986H1000V1004")
arrow("M298 1060H32V277H64")
text(
    64,
    1160,
    copy["footer"][0],
    "small",
)
parts.append("</svg>")
(root / "docs/assets/agent-loop.svg").write_text("\n".join(parts))
print("docs/assets/agent-loop.svg")
