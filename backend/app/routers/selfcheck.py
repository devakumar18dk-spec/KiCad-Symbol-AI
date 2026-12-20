"""Re-run the self-check on demand (e.g. after the user edited pins in the editor).
Pure report: it never changes the saved project or any pin."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.db_models import Project
from app.models.schemas import SymbolSchema
from app.services import pdf_service
from app.services.extraction_pipeline import collect_findings
from app.services.merge_service import parse_pdf_pin_table
from app.services.vision_providers import manager as vision_manager

router = APIRouter(prefix="/api/projects", tags=["selfcheck"])


class SelfCheckRequest(BaseModel):
    symbol: SymbolSchema | None = None  # check unsaved editor state instead of the stored symbol
    provider: str | None = None


class SelfCheckResponse(BaseModel):
    findings: list[dict]
    notes: list[str]
    ai_ran: bool
    ai_provider: str | None = None
    ai_dropped: int = 0
    datasheet_rows: int = 0  # how many pin rows were parsed from the datasheet table


@router.post("/{project_id}/self-check", response_model=SelfCheckResponse)
def run_self_check(project_id: str, request: SelfCheckRequest | None = None, db: Session = Depends(get_db)) -> SelfCheckResponse:
    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")
    if request and request.provider and request.provider not in vision_manager.all_providers():
        raise HTTPException(status_code=422, detail=f"Unknown provider '{request.provider}'. Options: {', '.join(vision_manager.all_providers())}")
    schema = (request.symbol if request and request.symbol else None) or (SymbolSchema(**project.symbol_json) if project.symbol_json else None)
    if schema is None:
        raise HTTPException(status_code=422, detail="No symbol to check yet -- run extraction first")

    pdf_text, pdf_pins, notes = "", [], []
    if project.datasheet_path:
        try:
            pdf_text = pdf_service.extract_pin_table_text(project.datasheet_path)
            pdf_pins = parse_pdf_pin_table(pdf_text)
        except pdf_service.PdfServiceError as exc:
            notes.append(f"Could not read the datasheet PDF: {exc}")
    else:
        notes.append("No datasheet on this project, so only rule checks were run.")

    model = schema.to_domain()
    try:
        findings, more_notes, stats = collect_findings(model.pins, pdf_pins, project.part_number, pdf_text, request.provider if request else None)
    except ValueError as exc:  # e.g. unknown provider name
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return SelfCheckResponse(
        findings=[f.as_dict() for f in findings],
        notes=notes + more_notes,
        ai_ran=stats.get("ai_ran", False),
        ai_provider=stats.get("self_check_ai_provider"),
        ai_dropped=stats.get("self_check_ai_dropped", 0),
        datasheet_rows=len(pdf_pins),
    )
