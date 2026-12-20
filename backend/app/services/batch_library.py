"""Batch library builder: turns many already-extracted parts into ONE zip.

Pure function (no DB, no HTTP) so it can be tested on its own. The zip holds one
folder per chosen format plus a manifest and a human-readable report, so a part that
failed never silently disappears -- it is listed with the reason.

    kicad/NE555.kicad_sym        (one file per part, per format)
    eagle/NE555.lbr
    easyeda/NE555.easyeda.json
    footprints/SOIC-8_3.9x4.9mm_P1.27mm.kicad_mod
    manifest.json
    REPORT.txt
"""

from __future__ import annotations

import io
import json
import zipfile
from dataclasses import dataclass, field

from app.models.schemas import SymbolSchema
from app.services.export_formats import EXPORT_FORMATS
from app.services.footprint_generator import FootprintError, FootprintSpec, build_footprint, render_kicad_mod


class BatchError(ValueError):
    """Request-level problem (nothing could be built, unknown format ...)."""


@dataclass
class BatchItem:
    project_id: str
    part_number: str
    symbol_json: dict | None


@dataclass
class PartResult:
    project_id: str
    part_number: str
    status: str = "ok"  # ok | skipped | failed
    files: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def _unique(name: str, taken: set[str]) -> str:
    base, n, out = name, 2, name
    while out.lower() in taken:
        out = f"{base}_{n}"
        n += 1
    taken.add(out.lower())
    return out


def build_library_zip(
    items: list[BatchItem],
    formats: list[str],
    footprint_family: str | None = None,
) -> tuple[bytes, dict]:
    """Returns (zip_bytes, manifest). Raises BatchError if nothing at all was built."""
    if not items:
        raise BatchError("No parts selected")
    keys = []
    for k in formats or ["kicad"]:
        k = k.lower()
        if k not in EXPORT_FORMATS:
            raise BatchError(f"Unknown export format '{k}'. Choose one of: {', '.join(EXPORT_FORMATS)}")
        if k not in keys:
            keys.append(k)

    results: list[PartResult] = []
    files: dict[str, str] = {}
    taken: dict[str, set[str]] = {k: set() for k in keys}
    seen_ids: set[str] = set()

    for it in items:
        res = PartResult(it.project_id, it.part_number)
        results.append(res)
        if it.project_id in seen_ids:
            res.status, res.notes = "skipped", ["duplicate selection"]
            continue
        seen_ids.add(it.project_id)
        if not it.symbol_json:
            res.status, res.notes = "skipped", ["no symbol yet - run extraction first"]
            continue
        try:
            model = SymbolSchema(**it.symbol_json).to_domain()
        except Exception as exc:  # corrupt/old row
            res.status, res.notes = "failed", [f"symbol data unreadable: {exc}"]
            continue

        for k in keys:
            fmt = EXPORT_FORMATS[k]
            try:
                text = fmt.generate(model)
            except fmt.error_type as exc:
                res.notes.append(f"{k}: {exc}")
                continue
            name = _unique(fmt.sanitize(it.part_number), taken[k])
            path = f"{k}/{name}.{fmt.extension}"
            files[path] = text
            res.files.append(path)
        if not res.files:
            res.status = "failed"

        if footprint_family:
            try:
                fp = build_footprint(FootprintSpec(family=footprint_family, pin_count=len(model.pins), part_number=it.part_number))
                # identical packages share ONE file (same name = same footprint)
                path = f"footprints/{fp.name}.kicad_mod"
                files.setdefault(path, render_kicad_mod(fp))
                res.files.append(path)
                res.notes.extend(f"footprint: {w}" for w in fp.warnings)
            except (FootprintError, ValueError) as exc:
                res.notes.append(f"footprint skipped: {exc}")

    if not files:
        raise BatchError("Nothing could be built: " + "; ".join(f"{r.part_number}: {' / '.join(r.notes)}" for r in results))

    manifest = {
        "formats": keys,
        "footprint_family": footprint_family,
        "parts": [r.__dict__ for r in results],
        "counts": {s: sum(1 for r in results if r.status == s) for s in ("ok", "skipped", "failed")},
    }
    lines = [f"Library: {manifest['counts']['ok']} ok, {manifest['counts']['skipped']} skipped, {manifest['counts']['failed']} failed", ""]
    for r in results:
        lines.append(f"[{r.status.upper()}] {r.part_number}")
        lines += [f"    {f}" for f in r.files] + [f"    note: {n}" for n in r.notes]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for path, text in files.items():
            z.writestr(path, text)
        z.writestr("manifest.json", json.dumps(manifest, indent=2))
        z.writestr("REPORT.txt", "\n".join(lines) + "\n")
    return buf.getvalue(), manifest
