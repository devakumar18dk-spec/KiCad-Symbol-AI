"""
OCR service -- wraps PaddleOCR for reading text off pinout images.

PaddleOCR gives pixel-space bounding polygons per detected text line. This
module converts those into merge_service.OcrToken objects with coordinates
normalized to 0-1 (so downstream side-inference logic doesn't care about
the actual image resolution).

The PaddleOCR engine is expensive to construct (loads detection +
recognition models), so it's created once per process and reused.
"""

from __future__ import annotations

import os
import threading

from PIL import Image

from app.models.domain import Pin
from app.services.merge_service import OcrToken, pair_ocr_tokens_into_pins
from app.utils.pin_dedupe import dedupe_pins_keep_highest_confidence

_engine_lock = threading.Lock()
_engine = None


class OcrServiceError(RuntimeError):
    pass


def _get_engine():
    global _engine
    if _engine is not None:
        return _engine
    with _engine_lock:
        if _engine is None:
            try:
                from paddleocr import PaddleOCR
            except ImportError as exc:
                raise OcrServiceError(
                    "paddleocr is not installed. Run: pip install paddleocr --break-system-packages"
                ) from exc
            _engine = PaddleOCR(use_angle_cls=True, lang="en", show_log=False)
    return _engine


def _box_center(box: list[list[float]]) -> tuple[float, float]:
    xs = [point[0] for point in box]
    ys = [point[1] for point in box]
    return sum(xs) / len(xs), sum(ys) / len(ys)


def extract_tokens(image_path: str) -> list[OcrToken]:
    """Run OCR on a single image and return normalized tokens."""
    if not os.path.isfile(image_path):
        raise OcrServiceError(f"Image not found at {image_path}")

    with Image.open(image_path) as img:
        width, height = img.size
    if width == 0 or height == 0:
        raise OcrServiceError(f"Image at {image_path} has zero dimensions")

    engine = _get_engine()
    raw_result = engine.ocr(image_path, cls=True)
    lines = raw_result[0] if raw_result else []
    if not lines:
        return []

    tokens: list[OcrToken] = []
    for line in lines:
        box, (text, confidence) = line[0], line[1]
        text = (text or "").strip()
        if not text:
            continue
        cx, cy = _box_center(box)
        tokens.append(OcrToken(text=text, confidence=float(confidence), x=cx / width, y=cy / height))
    return tokens


def extract_pins_from_images(image_paths: list[str]) -> list[Pin]:
    """Run OCR + pin-pairing on each image independently (pairing depends
    on that image's own layout), then merge duplicate pin numbers across
    images by keeping the highest-confidence read."""
    all_pins: list[Pin] = []
    for path in image_paths:
        tokens = extract_tokens(path)
        pins = pair_ocr_tokens_into_pins(tokens)
        all_pins.extend(pins)
    return dedupe_pins_keep_highest_confidence(all_pins)
