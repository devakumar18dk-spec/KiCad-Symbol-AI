"""Library audit: lint uploaded KiCad library files, and lint what this app generated for a part."""

from __future__ import annotations

import os
from dataclasses import asdict

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.db_models import Project
from app.models.schemas import SymbolSchema
from app.services import klc_lint, library_audit, part_package
from app.services.kicad_exporter import KiCadExportError, generate_kicad_sym

router = APIRouter(tags=["audit"])


@router.post("/api/audit/files")
async def audit_uploaded(files: list[UploadFile] = File(...)) -> dict:
    raw: list[tuple[str, bytes]] = []
    for f in files[: library_audit.MAX_UPLOAD_FILES + 1]:
        data = await f.read(library_audit.MAX_ZIP_TOTAL + 1)
        raw.append((f.filename or "file", data))
    try:
        reports = library_audit.audit_files(raw)
    except library_audit.AuditLimitError as exc:
        raise HTTPException(status_code=413, detail=str(exc)) from exc
    return {"reports": [asdict(r) for r in reports], "totals": library_audit.totals(reports),
            "covered_rules": klc_lint.COVERED,
            "note": "Checks a subset of the KiCad Library Convention; a clean result does not prove KLC compliance."}


@router.get("/api/projects/{project_id}/lint")
def lint_project(project_id: str, db: Session = Depends(get_db)) -> dict:
    """Lint the symbol and footprint this app would export for the part (the footprint carries its 3D link when a model exists)."""
    from app.routers import package as pkg
    p = db.get(Project, project_id)
    if p is None:
        raise HTTPException(status_code=404, detail="Part not found")
    reports = []
    if p.symbol_json:
        model = SymbolSchema(**p.symbol_json).to_domain()
        try:
            res = klc_lint.lint_symbol_lib(generate_kicad_sym(model))
        except KiCadExportError as exc:
            reports.append(library_audit.FileReport(f"{p.part_number}.kicad_sym", "symbol", error=str(exc)))
        else:
            reports.append(library_audit.FileReport(f"{p.part_number}.kicad_sym", "symbol", [
                {"name": n, "findings": [x.as_dict() for x in f], "summary": klc_lint.summarize(f)} for n, f in res.items()]))
    data = p.package_json or {}
    fp = part_package.footprint_of(data)
    if fp is not None:
        model_file = None
        if data.get("model") and os.path.isfile(pkg._model_path(p, data) or ""):
            model_file = part_package.model_file_name(p.part_number, data["model"].get("stored_as", "model.step"))
        text = part_package.footprint_text(fp, model_file, pkg._placement(data))
        reports.append(library_audit.audit_text(f"{fp.name}.kicad_mod", text))
    if not reports:
        raise HTTPException(status_code=422, detail="Nothing to lint yet: extract a symbol or choose a footprint first")
    return {"reports": [asdict(r) for r in reports], "totals": library_audit.totals(reports), "covered_rules": klc_lint.COVERED}
