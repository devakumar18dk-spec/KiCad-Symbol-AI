"""Render one page of a project's datasheet as a PNG for the editor's 'check against the source' pane, and guess which pages
hold the pin table and the package drawing. Pure PyMuPDF, no AI."""

from __future__ import annotations

import re

import fitz  # PyMuPDF

MIN_WIDTH, MAX_WIDTH = 320, 1600
MAX_HIGHLIGHT_CHARS = 40
MAX_PAGES_SCANNED = 80

PIN_WORDS = ("pin functions", "pin configuration", "pin description", "terminal functions", "pin assignment", "pinout", "pin definition", "pin names")
PKG_WORDS = ("mechanical data", "package outline", "package information", "package dimensions", "outline dimensions", "package drawing", "physical dimensions")
PIN_ROW = re.compile(r"^\s*\d{1,3}\s+[A-Za-z~/\\]")           # "3  IN+ A  I ..." rows of a pin table


def open_pdf(path: str) -> fitz.Document:
    return fitz.open(path)


def page_count(path: str) -> int:
    with open_pdf(path) as doc:
        return doc.page_count


def suggest_pages(path: str) -> dict:
    """{'pages': n, 'pins': index|None, 'package': index|None}. Heuristic, so the viewer always lets the person page around."""
    with open_pdf(path) as doc:
        n = doc.page_count
        best_pin, best_pkg = (0.0, None), (0.0, None)
        for i in range(min(n, MAX_PAGES_SCANNED)):
            text = doc[i].get_text()
            low = text.lower()
            rows = sum(1 for line in text.splitlines() if PIN_ROW.match(line))
            pin_score = sum(3 for w in PIN_WORDS if w in low) + min(rows, 12) * 0.5
            pkg_score = sum(3 for w in PKG_WORDS if w in low) + (2 if re.search(r"\bBSC\b|\bmillimeters\b|\bnom\b", low) else 0)
            if pin_score > best_pin[0]:
                best_pin = (pin_score, i)
            if pkg_score > best_pkg[0]:
                best_pkg = (pkg_score, i)
        return {"pages": n, "pins": best_pin[1] if best_pin[0] >= 3 else None, "package": best_pkg[1] if best_pkg[0] >= 3 else None}


def render_page(path: str, index: int, width: int = 900, highlight: str = "") -> bytes:
    """PNG of page `index` (0-based) scaled to `width` px. Occurrences of `highlight` are marked, so a clicked pin can be found on the page."""
    width = max(MIN_WIDTH, min(MAX_WIDTH, int(width)))
    with open_pdf(path) as doc:
        if not 0 <= index < doc.page_count:
            raise IndexError(index)
        page = doc[index]
        term = " ".join(highlight.split())[:MAX_HIGHLIGHT_CHARS]
        if term:
            for rect in page.search_for(term)[:40]:
                page.draw_rect(rect, color=None, fill=(1.0, 0.78, 0.2), fill_opacity=0.45, overlay=True)
        zoom = width / page.rect.width
        return page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False).tobytes("png")
