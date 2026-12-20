"""
PDF service -- everything that reads a datasheet PDF.

Uses PyMuPDF (imported as `fitz`) for:
  - plain text extraction (fed to merge_service.parse_pdf_pin_table)
  - locating which pages likely contain the pin description table
  - rasterizing pages to PNG (useful when a datasheet's only pinout
    diagram is embedded in the PDF rather than uploaded separately)
  - pulling out embedded raster images directly
"""

from __future__ import annotations

import os
from dataclasses import dataclass

import fitz  # PyMuPDF

PIN_TABLE_KEYWORDS = (
    "pin description", "pin assignment", "pin configuration", "pin configurations",
    "pin out", "pinout", "pin functions", "terminal function", "terminal assignment", "pin list",
)


class PdfServiceError(RuntimeError):
    pass


@dataclass
class ExtractedImage:
    path: str
    page_number: int
    width: int
    height: int


def _open(pdf_path: str) -> "fitz.Document":
    if not os.path.isfile(pdf_path):
        raise PdfServiceError(f"PDF not found at {pdf_path}")
    try:
        return fitz.open(pdf_path)
    except Exception as exc:  # pragma: no cover - fitz raises its own errors
        raise PdfServiceError(f"Could not open PDF: {exc}") from exc


def get_page_count(pdf_path: str) -> int:
    with _open(pdf_path) as doc:
        return doc.page_count


def extract_text(pdf_path: str) -> str:
    """Full plain-text contents of the PDF, page breaks preserved as \\f."""
    with _open(pdf_path) as doc:
        return "\f".join(page.get_text() for page in doc)


def extract_text_per_page(pdf_path: str) -> list[str]:
    with _open(pdf_path) as doc:
        return [page.get_text() for page in doc]


def find_pin_table_pages(pdf_path: str) -> list[int]:
    """Heuristic: 0-indexed page numbers whose text contains a common pin
    table heading. Used to prioritize which pages get regex-parsed (running
    the parser against the whole datasheet produces too many false
    positives from unrelated numbered lists)."""
    pages = extract_text_per_page(pdf_path)
    matches = []
    for index, text in enumerate(pages):
        lowered = text.lower()
        if any(keyword in lowered for keyword in PIN_TABLE_KEYWORDS):
            matches.append(index)
    return matches


def extract_pin_table_text(pdf_path: str) -> str:
    """Text most likely to contain the pin table: pages matched by
    find_pin_table_pages, or every page if no heading was found (better to
    over-scan than silently skip a datasheet with an unusual layout)."""
    pages = extract_text_per_page(pdf_path)
    matched = find_pin_table_pages(pdf_path)
    if not matched:
        return "\f".join(pages)
    return "\f".join(pages[i] for i in matched)


def render_page_as_image(pdf_path: str, page_number: int, output_path: str, dpi: int = 200) -> ExtractedImage:
    """Rasterize a single page to PNG. page_number is 0-indexed."""
    with _open(pdf_path) as doc:
        if page_number < 0 or page_number >= doc.page_count:
            raise PdfServiceError(f"Page {page_number} out of range (document has {doc.page_count} pages)")
        page = doc.load_page(page_number)
        zoom = dpi / 72.0
        pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom))
        pix.save(output_path)
        return ExtractedImage(path=output_path, page_number=page_number, width=pix.width, height=pix.height)


def extract_embedded_images(pdf_path: str, output_dir: str) -> list[ExtractedImage]:
    """Pull raster images embedded directly in the PDF (not full-page
    renders). Handy fallback when a datasheet's pinout diagram is a figure
    the user didn't think to screenshot separately."""
    os.makedirs(output_dir, exist_ok=True)
    extracted: list[ExtractedImage] = []
    with _open(pdf_path) as doc:
        for page_index in range(doc.page_count):
            page = doc.load_page(page_index)
            for image_index, image_info in enumerate(page.get_images(full=True)):
                xref = image_info[0]
                try:
                    base_image = doc.extract_image(xref)
                except Exception:
                    continue
                ext = base_image.get("ext", "png")
                width = base_image.get("width", 0)
                height = base_image.get("height", 0)
                if width < 150 or height < 150:  # skip icons/logos/bullets
                    continue
                filename = f"page{page_index + 1}_img{image_index + 1}.{ext}"
                out_path = os.path.join(output_dir, filename)
                with open(out_path, "wb") as f:
                    f.write(base_image["image"])
                extracted.append(ExtractedImage(path=out_path, page_number=page_index, width=width, height=height))
    return extracted


def get_metadata(pdf_path: str) -> dict:
    with _open(pdf_path) as doc:
        return dict(doc.metadata or {})
