"""Runs extraction for a project. Thin adapter over
app.services.extraction_pipeline -- see that module for the actual logic."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.db_models import Project, ProjectStatus
from app.models.schemas import ExtractionResponse, ExtractRequest, SymbolSchema
from app.services import learning_store
from app.services.extraction_pipeline import run_extraction_pipeline

router = APIRouter(prefix="/api/projects", tags=["extraction"])


@router.post("/{project_id}/extract", response_model=ExtractionResponse)
def extract_pins(project_id: str, request: ExtractRequest | None = None, db: Session = Depends(get_db)) -> ExtractionResponse:
    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")
    if not project.image_paths:
        raise HTTPException(status_code=422, detail="Project has no pinout images to extract from")

    provider = request.provider if request else None

    project.status = ProjectStatus.EXTRACTING
    db.commit()

    hints = learning_store.hints_for(db, project.part_number)  # from earlier human corrections; '' when none / disabled
    try:
        result, provider_usage = run_extraction_pipeline(
            part_number=project.part_number,
            reference=project.reference,
            datasheet_path=project.datasheet_path,
            image_paths=project.image_paths,
            provider=provider,
            hints=hints,
        )
    except ValueError as exc:
        project.status = ProjectStatus.EXTRACTION_FAILED
        project.error_message = str(exc)
        db.commit()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:  # unexpected failure -- don't leave status stuck on EXTRACTING
        project.status = ProjectStatus.EXTRACTION_FAILED
        project.error_message = f"Unexpected extraction error: {exc}"
        db.commit()
        raise HTTPException(status_code=500, detail=f"Extraction failed: {exc}") from exc

    schema = SymbolSchema.from_domain(result.symbol)
    project.symbol_json = schema.model_dump(mode="json")
    project.ai_original_json = learning_store.snapshot_original(project.symbol_json.get("pins", []), hinted=bool(hints))
    project.warnings_json = result.warnings
    project.extraction_stats_json = result.stats
    project.provider_usage_json = provider_usage
    project.status = ProjectStatus.EXTRACTED
    project.error_message = None
    db.commit()

    return ExtractionResponse(symbol=schema, warnings=result.warnings, stats=result.stats, provider_usage=provider_usage)
