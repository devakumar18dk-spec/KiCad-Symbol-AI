"""
Extraction pipeline orchestrator.

Wires together pdf_service, ocr_service, the vision provider manager, and
merge_service into the single call the extraction router needs. Kept as
its own module so the router stays a thin HTTP adapter.

The vision manager already falls back across AI providers internally (see
app.services.vision_providers.manager); this module's job is the next
level up -- if EVERY vision provider is unavailable, extraction still
proceeds on OCR + PDF alone rather than failing outright, because the
human verification step exists precisely to catch a partial result.
"""

from __future__ import annotations

import logging

from app.models.domain import Component, SymbolModel
from app.services import ocr_service, pdf_service
from app.services.merge_service import MergeResult, merge_extraction, parse_pdf_pin_table
from app.config import get_settings
from app.services.ai_reviewer import ai_review
from app.services.pin_reviewer import apply_findings, review_pins
from app.services.symbol_generator import layout_symbol
from app.services.vision_providers import manager as vision_manager

logger = logging.getLogger(__name__)


def run_extraction_pipeline(
    part_number: str,
    reference: str,
    datasheet_path: str | None,
    image_paths: list[str],
    provider: str | None = None,
    hints: str = "",
) -> tuple[MergeResult, dict[str, str]]:
    """
    Run PDF text parsing + OCR + Vision AI across all uploaded material for
    one component, merge the results, and lay out pin coordinates.

    `provider`: None for automatic fallback through the configured
    priority order, or an explicit provider name to force one.

    Returns (MergeResult, provider_usage) where provider_usage maps each
    image's filename to which AI provider actually produced its read (so
    the caller can tell the user "OpenAI succeeded" vs "OpenAI's quota was
    exhausted, Claude was used instead" -- see merge warnings below).

    Never raises for a partial/degraded extraction (e.g. vision entirely
    unavailable but OCR still found pins) -- only for genuinely unusable
    input (no images at all, or literally nothing extracted from anything).
    """
    if not image_paths:
        raise ValueError("At least one pinout image is required for extraction")

    component = Component(part_number=part_number, reference=reference or "U")
    warnings: list[str] = []

    pdf_pins = []
    pdf_text = ""
    if datasheet_path:
        try:
            pdf_text = pdf_service.extract_pin_table_text(datasheet_path)
            pdf_pins = parse_pdf_pin_table(pdf_text)
        except pdf_service.PdfServiceError as exc:
            warnings.append(f"Could not read the datasheet PDF: {exc}")

    vision_pins: list = []
    provider_usage: dict[str, str] = {}
    try:
        vision_pins, vision_notes, provider_usage = vision_manager.extract_pins_from_images(
            image_paths, part_number, context_text=pdf_text, provider=provider, hints=hints
        )
        warnings.extend(vision_notes)
        distinct_providers = set(provider_usage.values())
        if len(distinct_providers) > 1:
            display_names = {p.name: p.display_name for p in vision_manager.all_providers().values()}
            used_desc = ", ".join(
                f"{img}: {display_names.get(prov, prov)}" for img, prov in provider_usage.items()
            )
            warnings.append(
                f"Different images were processed by different AI providers due to automatic "
                f"fallback ({used_desc})."
            )
    except vision_manager.NoVisionProviderAvailableError as exc:
        logger.warning("Vision extraction unavailable: %s", exc)
        warnings.append(f"AI vision extraction was unavailable ({exc}). Falling back to OCR only -- please review pin data carefully.")

    ocr_pins: list = []
    try:
        ocr_pins = ocr_service.extract_pins_from_images(image_paths)
    except ocr_service.OcrServiceError as exc:
        logger.warning("OCR extraction failed: %s", exc)
        warnings.append(f"OCR extraction was unavailable ({exc}).")

    if not vision_pins and not ocr_pins and not pdf_pins:
        raise ValueError(
            "No pin data could be extracted from the uploaded files. Try clearer "
            "pinout images, or add pins manually in the editor."
        )

    result = merge_extraction(component, vision_pins, ocr_pins, pdf_pins)
    result.warnings = warnings + result.warnings
    _self_check(result, pdf_pins, part_number, pdf_text, provider)
    layout_symbol(result.symbol)
    return result, provider_usage


def collect_findings(
    pins: list, pdf_pins: list, part_number: str = "", pdf_text: str = "", provider: str | None = None
) -> tuple[list, list[str], dict]:
    """Run the self-check (rules, then optional AI) and RETURN findings, notes and stats
    without touching any pin. Shared by extraction and the 're-run self-check' endpoint."""
    findings = review_pins(pins, pdf_pins)
    notes: list[str] = []
    stats: dict = {"ai_ran": False}
    if get_settings().ai_self_check and pdf_text.strip() and any(p.is_configured() for p in vision_manager.all_providers().values()):
        ai = ai_review(
            part_number, pins, pdf_text,
            ask=lambda system, user: vision_manager.complete_text(system, user, provider),
            skip_pins={f.pin for f in findings if f.pin},
        )
        findings.extend(ai.findings)
        stats["ai_ran"] = ai.provider is not None
        if ai.note:
            notes.append(ai.note)
        if ai.dropped:
            stats["self_check_ai_dropped"] = ai.dropped
        if ai.provider:
            stats["self_check_ai_provider"] = ai.provider
    return findings, notes, stats


def _self_check(result: MergeResult, pdf_pins: list, part_number: str = "", pdf_text: str = "", provider: str | None = None) -> None:
    """Self-check pass at extraction time. Only lowers confidence and adds warnings --
    never edits a pin."""
    try:
        findings, notes, stats = collect_findings(result.symbol.pins, pdf_pins, part_number, pdf_text, provider)
    except Exception as exc:  # a reviewer bug must never break extraction
        logger.exception("self-check failed")
        result.warnings.append(f"Self-check could not run ({exc}).")
        return
    result.warnings.extend(notes)
    result.stats.update({k: v for k, v in stats.items() if k != "ai_ran"})
    result.warnings.extend(apply_findings(result.symbol.pins, findings))
    result.stats["self_check"] = [f.as_dict() for f in findings]
    result.stats["low_confidence_count"] = sum(1 for p in result.symbol.pins if p.confidence < 0.6)


def relayout(symbol: SymbolModel, reset_order: bool = False) -> SymbolModel:
    """Recompute coordinates after the user edits pins in the verification
    editor (side/order changes need new x/y and body size)."""
    return layout_symbol(symbol, reset_order=reset_order)
