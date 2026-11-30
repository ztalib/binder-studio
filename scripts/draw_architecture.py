"""Render the editable workflow copy as an exact, automatically wrapped SVG."""

from html import escape
from pathlib import Path
import textwrap

root = Path(__file__).resolve().parents[1]
copy = {}
section = None
for line in (root / "docs/assets/agent-loop-text.md").read_text().splitlines():
    if line.startswith("## "):
        section = line[3:]
        copy[section] = []
    elif section and line.strip():
        copy[section].append(line)

parts = []
width = 1800


def text(x, y, value, size=22, color="#35525c", weight=400):
    parts.append(
        f'<text x="{x}" y="{y}" font-size="{size}" fill="{color}" font-weight="{weight}">{escape(value)}</text>'
    )


def wrapped(value, available, size=22):
    return textwrap.wrap(
        value,
        width=int(available / (size * 0.56)),
        break_long_words=False,
        break_on_hyphens=False,
    )


def height(key, w):
    title = len(wrapped(copy[key][0], w - 56, 27)) * 34
    body = sum(len(wrapped(line, w - 56)) * 29 + 14 for line in copy[key][1:])
    return 65 + title + 8 + body + 16


def card(key, x, y, w, h, tint="#ffffff", accent="#167d83"):
    parts.append(
        f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="18" fill="{tint}" stroke="#c7d8dd" stroke-width="2"/>'
    )
    parts.append(
        f'<rect x="{x + 26}" y="{y + 24}" width="44" height="5" rx="2" fill="{accent}"/>'
    )
    yy = y + 65
    for line in wrapped(copy[key][0], w - 56, 27):
        text(x + 28, yy, line, 27, "#173b46", 700)
        yy += 34
    yy += 8
    for field in copy[key][1:]:
        for i, line in enumerate(wrapped(field, w - 56)):
            # Field names remain visible without multiplying headings.
            text(
                x + 28,
                yy,
                line,
                weight=600
                if field in ("ProteinMPNN", "Boltz", "RFdiffusion via NVIDIA")
                else 400,
            )
            yy += 29
        yy += 14
    assert yy - 14 <= y + h - 8, (key, yy, y + h)


def arrow(points, color="#66868e", dashed=False):
    # Explicit polygon arrowheads also render in ImageMagick.
    for (x1, y1), (x2, y2) in zip(points, points[1:]):
        horizontal = y1 == y2
        length = abs(x2 - x1) if horizontal else abs(y2 - y1)
        x, y = min(x1, x2), min(y1, y2)
        if dashed:
            for offset in range(0, int(length), 16):
                segment = min(9, length - offset)
                xx, yy = (x + offset, y - 1.5) if horizontal else (x - 1.5, y + offset)
                w, h = (segment, 3) if horizontal else (3, segment)
                parts.append(
                    f'<rect x="{xx}" y="{yy}" width="{w}" height="{h}" fill="{color}"/>'
                )
        else:
            xx, yy = (x, y - 1.5) if horizontal else (x - 1.5, y)
            w, h = (length, 3) if horizontal else (3, length)
            parts.append(
                f'<rect x="{xx}" y="{yy}" width="{w}" height="{h}" fill="{color}"/>'
            )
    (ax, ay), (bx, by) = points[-2:]
    dx = (bx > ax) - (bx < ax)
    dy = (by > ay) - (by < ay)
    tip = [
        (bx, by),
        (bx - 12 * dx + 5 * dy, by - 12 * dy - 5 * dx),
        (bx - 12 * dx - 5 * dy, by - 12 * dy + 5 * dx),
    ]
    parts.append(
        '<polygon points="'
        + " ".join(f"{x},{y}" for x, y in tip)
        + f'" fill="{color}"/>'
    )


text(72, 62, "BINDER STUDIO", 19, "#167d83", 700)
text(72, 119, copy["heading"][0], 48, "#173b46", 700)
text(72, 160, copy["heading"][1], 24)
entry_y = 202
entry_h = max(height(k, 800) for k in ("ui", "notebook"))
card("ui", 72, entry_y, 800, entry_h, "#e9f5f4")
card("notebook", 928, entry_y, 800, entry_h, "#efecf9", "#7a63ad")
shared_y = entry_y + entry_h + 43
text(370, shared_y, copy["shared"][0], 23, "#173b46", 600)
y = shared_y + 75
plan_y = y
h = max(height(k, 800) for k in ("define", "plan"))
card("define", 72, y, 800, h)
card("plan", 928, y, 800, h, "#f2effa", "#7a63ad")
arrow([(872, y + h / 2), (928, y + h / 2)])
arrow([(472, entry_y + entry_h), (472, shared_y - 27)])
arrow([(1328, entry_y + entry_h), (1328, shared_y - 27)])
arrow([(472, shared_y + 18), (472, y)])
y += h + 62
launch_h = height("launch", 1656)
card("launch", 72, y, 1656, launch_h, "#e9f5f4")
arrow([(1328, y - 62), (1328, y)])
y += launch_h + 68
tool_h = max(height(k, 520) for k in ("rfdiffusion", "proteinmpnn", "boltz"))
for key, x in zip(("rfdiffusion", "proteinmpnn", "boltz"), (72, 640, 1208)):
    card(key, x, y, 520, tool_h)
arrow([(332, y - 68), (332, y)])
arrow([(592, y + tool_h / 2), (640, y + tool_h / 2)])
arrow([(1160, y + tool_h / 2), (1208, y + tool_h / 2)])
y += tool_h + 78
review_y = y
review_h = max(height(k, 800) for k in ("assess", "review"))
card("assess", 72, y, 800, review_h)
card("review", 928, y, 800, review_h, "#f2effa", "#7a63ad")
arrow([(1468, y - 78), (1468, y - 39), (472, y - 39), (472, y)])
arrow([(872, y + review_h / 2), (928, y + review_h / 2)])
y += review_h + 78
text(72, y - 48, copy["branch-label"][0], 24, "#173b46", 600)
y += 54
branch_h = max(height(k, 520) for k in ("iterate", "af3", "wetlab"))
for key, x, tint, accent in [
    ("iterate", 72, "#e9f5f4", "#167d83"),
    ("af3", 640, "#fcf4e4", "#a17b35"),
    ("wetlab", 1208, "#efecf9", "#7a63ad"),
]:
    card(key, x, y, 520, branch_h, tint, accent)
    arrow(
        [(1328, review_y + review_h), (1328, y - 92), (x + 260, y - 92), (x + 260, y)]
    )
# Return routes stay outside every card and use dashed lines for feedback.
arrow(
    [
        (72, y + branch_h / 2),
        (30, y + branch_h / 2),
        (30, plan_y - 35),
        (1328, plan_y - 35),
        (1328, plan_y),
    ],
    "#167d83",
    True,
)
arrow(
    [
        (1160, y + branch_h / 2),
        (1184, y + branch_h / 2),
        (1184, review_y + review_h + 30),
        (1768, review_y + review_h + 30),
        (1768, review_y + review_h / 2),
        (1728, review_y + review_h / 2),
    ],
    "#a17b35",
    True,
)
height_total = y + branch_h + 55
svg = (
    f'''<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height_total}" viewBox="0 0 {width} {height_total}" role="img" aria-labelledby="title desc">
<title id="title">How Binder Studio works</title>
<desc id="desc">Browser UI and Python notebook share one engine. Define, propose, approve, generate, predict and assess. Review branches into another design round, an AlphaFold 3 check or a proposed wet-lab set.</desc>
<rect width="{width}" height="{height_total}" fill="#f5f8fa"/>
<g font-family="Arial,Helvetica,sans-serif">'''
    + "\n".join(parts)
    + "</g></svg>\n"
)
(root / "docs/assets/agent-loop.svg").write_text(svg)
print(f"docs/assets/agent-loop.svg ({width} × {height_total})")
