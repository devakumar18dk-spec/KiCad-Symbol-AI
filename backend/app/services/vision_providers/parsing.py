"""Shared image loading and JSON-response parsing so each provider file
only has to deal with its own SDK's calling convention, not with base64
encoding or pin validation logic three separate times."""

from __future__ import annotations

import base64
import json
import os
import re

from app.models.domain import Pin, PinSide, PinType

_VALID_TYPES = {t.value for t in PinType}
_VALID_SIDES = {s.value for s in PinSide}

_EXT_TO_MIME = {
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "png": "image/png",
    "webp": "image/webp",
}


def _mime_for(image_path: str) -> str:
    ext = os.path.splitext(image_path)[1].lower().lstrip(".")
    return _EXT_TO_MIME.get(ext, "image/png")


def read_image_bytes(image_path: str) -> tuple[bytes, str]:
    """Raw bytes + mime type (e.g. 'image/png'). Used by SDKs (Anthropic,
    Google) that accept image bytes/base64 with an explicit mime field."""
    if not os.path.isfile(image_path):
        raise FileNotFoundError(f"Image not found at {image_path}")
    with open(image_path, "rb") as f:
        return f.read(), _mime_for(image_path)


def encode_image_data_uri(image_path: str) -> tuple[str, str]:
    """Base64 string + short media type ('png'/'jpeg'/'webp'), for SDKs
    (OpenAI) that take a data: URI rather than raw bytes."""
    data, mime = read_image_bytes(image_path)
    return base64.b64encode(data).decode("ascii"), mime.split("/")[-1]


def strip_markdown_fence(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    return text.strip()


def parse_json_text(text: str) -> dict:
    try:
        return json.loads(strip_markdown_fence(text))
    except json.JSONDecodeError as exc:
        raise ValueError(f"Response was not valid JSON: {exc}") from exc


def parse_pins_payload(data: dict, source: str = "vision") -> tuple[list[Pin], str]:
    """Convert an already-parsed {"pins": [...], "notes": "..."} dict into
    Pin objects. Shared by every provider regardless of how they each got
    to a Python dict (JSON string parsing for OpenAI/Google, a native
    tool-call input for Anthropic)."""
    raw_pins = data.get("pins", [])
    if not isinstance(raw_pins, list):
        raise ValueError("Response is missing a 'pins' array")

    pins: list[Pin] = []
    for raw in raw_pins:
        if not isinstance(raw, dict):
            continue
        number = str(raw.get("number", "")).strip()
        if not number:
            continue
        type_str = str(raw.get("type", "unspecified")).strip().lower()
        side_str = str(raw.get("side", "left")).strip().lower()
        pin_type = PinType(type_str) if type_str in _VALID_TYPES else PinType.UNSPECIFIED
        pin_side = PinSide(side_str) if side_str in _VALID_SIDES else PinSide.LEFT
        confidence = raw.get("confidence", 0.7)
        try:
            confidence = max(0.0, min(1.0, float(confidence)))
        except (TypeError, ValueError):
            confidence = 0.7
        pins.append(
            Pin(
                number=number,
                name=str(raw.get("name", "")).strip(),
                type=pin_type,
                side=pin_side,
                source=source,
                confidence=confidence,
            )
        )
    notes_raw = data.get("notes", "")
    notes = notes_raw if isinstance(notes_raw, str) else ""
    return pins, notes
