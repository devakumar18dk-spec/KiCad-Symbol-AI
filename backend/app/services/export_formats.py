"""
Registry of export formats. To add a new EDA tool: write an exporter module
with a `generate_*(model) -> str` function and an error class, then add one
ExportFormat line below. The router and tests pick it up automatically.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from app.models.domain import SymbolModel
from app.services.eagle_exporter import EagleExportError, generate_eagle_lbr, sanitize_name
from app.services.easyeda_exporter import EasyedaExportError, generate_easyeda_json
from app.services.kicad_exporter import KiCadExportError, generate_kicad_sym, sanitize_lib_id

DEFAULT_FORMAT = "kicad"


@dataclass(frozen=True)
class ExportFormat:
    key: str
    label: str
    extension: str
    generate: Callable[[SymbolModel], str]
    error_type: type[Exception]
    sanitize: Callable[[str], str]
    uses_footprint: bool = False  # generate(model, footprint=...) can embed the part's real footprint


EXPORT_FORMATS: dict[str, ExportFormat] = {
    "kicad": ExportFormat("kicad", "KiCad (.kicad_sym)", "kicad_sym", generate_kicad_sym, KiCadExportError, sanitize_lib_id),
    "eagle": ExportFormat("eagle", "EAGLE / Fusion (.lbr)", "lbr", generate_eagle_lbr, EagleExportError, sanitize_name, uses_footprint=True),
    "easyeda": ExportFormat("easyeda", "EasyEDA Standard (.easyeda.json)", "easyeda.json", generate_easyeda_json, EasyedaExportError, sanitize_name),
}


def generate_text(fmt: ExportFormat, model: SymbolModel, footprint=None) -> str:
    """Run an exporter, handing the footprint only to formats that can use it."""
    return fmt.generate(model, footprint=footprint) if (fmt.uses_footprint and footprint is not None) else fmt.generate(model)


def get_format(key: str | None) -> ExportFormat:
    """Look up a format; raises KeyError with the valid choices if unknown."""
    key = (key or DEFAULT_FORMAT).lower()
    if key not in EXPORT_FORMATS:
        raise KeyError(f"Unknown export format '{key}'. Choose one of: {', '.join(EXPORT_FORMATS)}")
    return EXPORT_FORMATS[key]
