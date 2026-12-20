"""One-file PDF 'part sheet' for a part: footprint drawing, key facts, pin table and a verification status.

The status block says what was checked by a program, and what was NOT (the datasheet itself is never 'verified' by
this sheet: a person still has to compare pins and pads with the source). Pure PyMuPDF drawing, no AI, no network.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

import fitz  # PyMuPDF

from app.models.domain import Pin
from app.services.footprint_generator import Footprint

PAGE_W, PAGE_H = 595.0, 842.0           # A4 in points
MARGIN = 40.0
ROWS_PER_PAGE = 58
INK, GREY, LIGHT = (0.1, 0.12, 0.15), (0.42, 0.45, 0.5), (0.9, 0.92, 0.94)
GREEN, AMBER, RED, BLUE = (0.09, 0.55, 0.27), (0.8, 0.5, 0.05), (0.8, 0.15, 0.15), (0.15, 0.4, 0.85)
COPPER, PIN1 = (0.78, 0.42, 0.32), (0.15, 0.4, 0.85)


@dataclass
class Check:
    label: str
    state: str          # "pass" | "warn" | "fail" | "none" (not checked)
    detail: str = ""


@dataclass
class SheetInput:
    part_number: str
    reference: str = "U"
    manufacturer: str = ""
    description: str = ""
    datasheet_url: str = ""
    pins: list[Pin] = field(default_factory=list)
    footprint: Footprint | None = None
    checks: list[Check] = field(default_factory=list)
    review_state: str = "draft"
    generated: str = ""


def _t(text: object, limit: int = 60) -> str:
    """Base-14 PDF fonts only cover Latin-1: replace anything else so a pin name can never break the sheet."""
    s = str(text).replace("\n", " ").strip()
    s = "".join(c if ord(c) < 256 and (c.isprintable()) else "?" for c in s)
    return s if len(s) <= limit else s[: limit - 1] + "~"


def _natural(text: str):
    import re
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", text)]


def draw_footprint(page: fitz.Page, fp: Footprint, box: fitz.Rect) -> float:
    """Draw pads, courtyard, silk/fab lines into `box` (scaled to fit, y down like KiCad). Returns pt per mm."""
    x0, y0, x1, y1 = fp.courtyard
    for p in fp.pads:
        x0, y0 = min(x0, p.x - p.width / 2), min(y0, p.y - p.height / 2)
        x1, y1 = max(x1, p.x + p.width / 2), max(y1, p.y + p.height / 2)
    w, h = max(x1 - x0, 0.1), max(y1 - y0, 0.1)
    s = min((box.width - 8) / w, (box.height - 8) / h)
    ox = box.x0 + (box.width - w * s) / 2 - x0 * s
    oy = box.y0 + (box.height - h * s) / 2 - y0 * s
    pt = lambda x, y: fitz.Point(ox + x * s, oy + y * s)
    page.draw_rect(box, color=LIGHT, fill=(0.985, 0.987, 0.99), width=0.6)
    cx0, cy0, cx1, cy1 = fp.courtyard
    page.draw_rect(fitz.Rect(pt(cx0, cy0), pt(cx1, cy1)), color=(0.6, 0.2, 0.6), width=0.5, dashes="[3 2] 0")
    for ln in fp.lines:
        col = INK if "SilkS" in ln.layer else GREY
        page.draw_line(pt(ln.x1, ln.y1), pt(ln.x2, ln.y2), color=col, width=max(0.4, ln.width * s * (0.9 if "SilkS" in ln.layer else 0.6)))
    for c in fp.circles:
        page.draw_circle(pt(c.cx, c.cy), max(c.radius * s, 0.6), color=INK if "SilkS" in c.layer else GREY, width=0.5)
    first = min((p.number for p in fp.pads if p.number), key=_natural, default="")
    for p in sorted(fp.pads, key=lambda p: p.number == ""):      # unnumbered paste openings under the numbered pads
        r = fitz.Rect(pt(p.x - p.width / 2, p.y - p.height / 2), pt(p.x + p.width / 2, p.y + p.height / 2))
        fill = PIN1 if p.number and p.number == first else COPPER
        if not p.number:
            page.draw_rect(r, color=(0.5, 0.5, 0.5), width=0.3, fill=None)
            continue
        if p.shape == "oval" or p.kind == "thru_hole" and p.shape != "rect":
            page.draw_oval(r, color=fill, fill=fill, fill_opacity=0.85, width=0.4)
        else:
            page.draw_rect(r, color=fill, fill=fill, fill_opacity=0.85, width=0.4, radius=0.2 if p.shape == "roundrect" else None)
        if p.drill:
            page.draw_circle(r.tl + (r.br - r.tl) / 2, p.drill * s / 2, color=(1, 1, 1), fill=(1, 1, 1), width=0.2)
        if min(r.width, r.height) >= 5 or (len(p.number) == 1 and min(r.width, r.height) >= 3.6):
            size = max(3.5, min(7.0, min(r.width, r.height) * 0.75))
            c = (r + (0, 0, 0, 0)).tl + (r.br - r.tl) / 2
            page.insert_text(fitz.Point(c.x - size * 0.3 * len(p.number), c.y + size * 0.33), _t(p.number, 4), fontsize=size, color=(1, 1, 1) if p.drill is None else INK)
    return s


def _state_style(state: str) -> tuple[str, tuple]:
    return {"pass": ("PASS", GREEN), "warn": ("LOOK", AMBER), "fail": ("FAIL", RED), "none": ("NOT CHECKED", GREY)}[state]


def render(inp: SheetInput) -> bytes:
    doc = fitz.open()
    page = doc.new_page(width=PAGE_W, height=PAGE_H)
    text = lambda x, y, s, size=9, color=INK, font="helv": page.insert_text(fitz.Point(x, y), _t(s, 110), fontsize=size, color=color, fontname=font)
    # ---- header
    text(MARGIN, 58, inp.part_number, 22, INK, "hebo")
    sub = " | ".join(x for x in (inp.manufacturer, inp.description) if x)
    if sub:
        text(MARGIN, 76, sub, 10, GREY)
    text(MARGIN, 92, f"Reference {inp.reference}   Review: {inp.review_state}   Generated {inp.generated or dt.date.today().isoformat()}", 8, GREY)
    if inp.datasheet_url:
        text(MARGIN, 104, f"Datasheet: {inp.datasheet_url}", 8, BLUE)
    page.draw_line(fitz.Point(MARGIN, 112), fitz.Point(PAGE_W - MARGIN, 112), color=LIGHT, width=1)

    # ---- footprint
    top = 126.0
    box = fitz.Rect(MARGIN, top, MARGIN + 280, top + 250)
    fp = inp.footprint
    text(MARGIN, top - 4, "Footprint", 10, INK, "hebo")
    if fp is None:
        page.draw_rect(box, color=LIGHT, width=0.6)
        text(box.x0 + 12, box.y0 + 24, "No footprint chosen for this part.", 9, GREY)
    else:
        draw_footprint(page, fp, box)
        text(box.x0 + 4, box.y1 + 11, "Blue = first pad, copper = other pads, dashed = courtyard. Not to a fixed scale.", 6.5, GREY)
        x0, y0, x1, y1 = fp.courtyard
        numbered = [p for p in fp.pads if p.number]
        facts = [("Name", fp.name), ("Type", "through-hole" if fp.attr == "through_hole" else "surface mount"), ("Pads", f"{len(numbered)} numbered"),
                 ("Courtyard", f"{x1 - x0:.2f} x {y1 - y0:.2f} mm"), ("Pad size (first)", f"{numbered[0].width:.2f} x {numbered[0].height:.2f} mm" if numbered else "-")]
        sp = fp.spec
        for key, label in (("pitch", "Pitch"), ("body_width", "Body width"), ("body_length", "Body length"), ("body_height", "Body height (3D)"), ("standoff", "Standoff (3D)")):
            v = getattr(sp, key, None)
            if v:
                facts.append((label, f"{v:g} mm"))
        fx, fy = MARGIN + 296, top + 14
        text(fx, top - 4, "Key facts", 10, INK, "hebo")
        for k, v in facts:
            text(fx, fy, k, 8, GREY)
            text(fx + 88, fy, v, 8.5, INK)
            fy += 14
        for w in fp.warnings[:4]:
            fy += 4
            page.insert_textbox(fitz.Rect(fx, fy - 8, PAGE_W - MARGIN, fy + 28), "Note: " + _t(w, 220), fontsize=7.5, color=AMBER)
            fy += 30

    # ---- verification status
    y = top + 280
    text(MARGIN, y, "Verification status", 10, INK, "hebo")
    y += 14
    for c in inp.checks:
        label, col = _state_style(c.state)
        page.draw_rect(fitz.Rect(MARGIN, y - 8, MARGIN + 62, y + 3), color=col, fill=col, fill_opacity=0.14, width=0.5)
        text(MARGIN + 4, y, label, 6.5, col, "hebo")
        text(MARGIN + 70, y, c.label, 8, INK, "hebo")
        if c.detail:
            page.insert_textbox(fitz.Rect(MARGIN + 250, y - 8.5, PAGE_W - MARGIN, y + 22), _t(c.detail, 200), fontsize=7.5, color=GREY)
        y += 24 if c.detail and len(c.detail) > 55 else 15
    y += 6
    page.insert_textbox(fitz.Rect(MARGIN, y, PAGE_W - MARGIN, y + 40),
                        "A program checked geometry and file rules only. Nothing here proves the pins or pad sizes are right: compare them with the manufacturer's datasheet before ordering boards.",
                        fontsize=8, color=RED)

    # ---- pin table (paginated)
    pins = sorted(inp.pins, key=lambda p: _natural(p.number))
    y = max(y + 52, 560.0)
    pn = 1
    cols = (MARGIN, MARGIN + 50, MARGIN + 220, MARGIN + 330, MARGIN + 400)
    heads = ("Pin", "Name", "Type", "Side", "Confidence")

    def table_head(pg, yy):
        pg.insert_text(fitz.Point(MARGIN, yy - 14), "Pins" + (f" ({len(pins)})" if pn == 1 else " (continued)"), fontsize=10, color=INK, fontname="hebo")
        for cx, h in zip(cols, heads):
            pg.insert_text(fitz.Point(cx, yy), h, fontsize=7.5, color=GREY, fontname="hebo")
        pg.draw_line(fitz.Point(MARGIN, yy + 3), fitz.Point(PAGE_W - MARGIN, yy + 3), color=LIGHT, width=0.8)
        return yy + 14

    cur = page
    y = table_head(cur, y)
    for p in pins:
        if y > PAGE_H - 50:
            pn += 1
            cur = doc.new_page(width=PAGE_W, height=PAGE_H)
            y = table_head(cur, 70.0)
        vals = (p.number, p.name, getattr(p.type, "value", p.type), getattr(p.side, "value", p.side), f"{p.confidence:.2f} ({p.source})")
        for cx, v in zip(cols, vals):
            cur.insert_text(fitz.Point(cx, y), _t(v, 36), fontsize=8, color=INK)
        y += 11
    if not pins:
        cur.insert_text(fitz.Point(MARGIN, y), "No symbol pins yet.", fontsize=8.5, color=GREY)
    for i, pg in enumerate(doc, 1):
        pg.insert_text(fitz.Point(PAGE_W - MARGIN - 40, PAGE_H - 24), f"page {i} / {doc.page_count}", fontsize=7, color=GREY)
        pg.insert_text(fitz.Point(MARGIN, PAGE_H - 24), "Made by KiCad Symbol AI. Confidence is the extraction's own score, not proof.", fontsize=7, color=GREY)
    return doc.tobytes()
