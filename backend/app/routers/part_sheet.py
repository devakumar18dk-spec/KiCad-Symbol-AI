"""GET /api/projects/{id}/part-sheet.pdf : a printable sheet with the footprint, pin table and verification status."""

from __future__ import annotations

import os

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.db_models import Project
from app.models.schemas import SymbolSchema
from app.services import land_check, part_package
from app.services import part_sheet as ps

router = APIRouter(prefix="/api/projects", tags=["part-sheet"])


def build_checks(p: Project, fp, symbol, status: dict, lint: dict | None, land: dict | None) -> list[ps.Check]:
    out: list[ps.Check] = []
    if symbol is None or fp is None:
        out.append(ps.Check("Symbol pins match footprint pads", "none", "Needs both a symbol and a footprint."))
    else:
        c = status.get("consistency") or {}
        out.append(ps.Check("Symbol pins match footprint pads", "pass" if c.get("ok") else "fail",
                            "Every symbol pin has a pad and every pad a pin." if c.get("ok") else " ".join(c.get("messages", []))))
    if lint is None:
        out.append(ps.Check("Library rules (KLC-style subset)", "none", "Nothing to check yet."))
    else:
        t = lint["totals"]
        state = "fail" if t["error"] or t["unreadable"] else "warn" if t["warning"] else "pass"
        out.append(ps.Check("Library rules (KLC-style subset)", state,
                            f"{t['error']} errors, {t['warning']} warnings, {t['info']} notes. Covers part of the KiCad Library Convention only."))
    model = status.get("model")
    if fp is None:
        out.append(ps.Check("3D model", "none", "No footprint."))
    elif not model:
        out.append(ps.Check("3D model", "none", "No 3D model yet."))
    elif status.get("model_stale"):
        out.append(ps.Check("3D model", "warn", "Made from an earlier footprint: rebuild it."))
    else:
        generated = model.get("generated")
        out.append(ps.Check("3D model", "pass", ("Generated from the footprint with typical or datasheet height." if generated else "Uploaded model; size checked against the pads.")
                            + " Opened with OpenCascade, not in a CAD GUI."))
    if land is None:
        out.append(ps.Check("Footprint vs drawing in the datasheet", "none", "No datasheet file or no footprint."))
    elif not land.get("found"):
        out.append(ps.Check("Footprint vs drawing in the datasheet", "none", land.get("reason", "No vector land pattern found.")))
    else:
        out.append(ps.Check("Footprint vs drawing in the datasheet", "pass" if land["verdict"] == "agrees" else "warn",
                            f"Page {land['page'] + 1}: " + " ".join(land["findings"]) + " Pitch and pin 1 are not checked by this."))
    rs = p.review_state or "draft"
    out.append(ps.Check("Human review", "pass" if rs == "approved" else "none", f"State: {rs}." + ("" if rs == "approved" else " Not approved by a reviewer.")))
    return out


@router.get("/{project_id}/part-sheet.pdf")
def part_sheet_pdf(project_id: str, db: Session = Depends(get_db)) -> Response:
    from app.routers import audit as audit_router
    from app.routers import package as pkg
    p = db.get(Project, project_id)
    if p is None:
        raise HTTPException(status_code=404, detail="Part not found")
    if not p.symbol_json and not (p.package_json or {}).get("footprint"):
        raise HTTPException(status_code=422, detail="Nothing to show yet: extract a symbol or choose a footprint first")
    symbol = SymbolSchema(**p.symbol_json).to_domain() if p.symbol_json else None
    fp = part_package.footprint_of(p.package_json)
    status = pkg._status(p).model_dump()
    try:
        lint = audit_router.lint_project(project_id, db)
    except HTTPException:
        lint = None
    land = None
    if fp is not None and p.datasheet_path and os.path.isfile(p.datasheet_path):
        try:
            land = land_check.check_pdf(fp, p.datasheet_path)
        except Exception:      # a damaged PDF must not stop the sheet; it just says "not checked"
            land = {"found": False, "reason": "The datasheet could not be read for this check."}
    comp = symbol.component if symbol else None
    data = ps.render(ps.SheetInput(
        part_number=p.part_number, reference=p.reference or "U", manufacturer=comp.manufacturer if comp else "",
        description=comp.description if comp else "", datasheet_url=comp.datasheet_url if comp else "",
        pins=symbol.pins if symbol else [], footprint=fp, checks=build_checks(p, fp, symbol, status, lint, land),
        review_state=p.review_state or "draft"))
    name = "".join(c if c.isalnum() or c in "-_." else "_" for c in p.part_number) or "part"
    return Response(content=data, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{name}_part_sheet.pdf"'})
