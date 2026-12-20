"""Read and update a project's canonical symbol JSON. The PUT endpoint is
what the interactive verification editor calls on every save -- it
re-runs the layout engine so pin coordinates stay consistent with
whatever side/order the user just changed."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.db_models import Project, ProjectStatus
from app.models.schemas import SymbolSchema, UpdateSymbolRequest
from app.services import learning_store
from app.services.extraction_pipeline import relayout

router = APIRouter(prefix="/api/projects", tags=["symbol"])


@router.get("/{project_id}/symbol", response_model=SymbolSchema)
def get_symbol(project_id: str, db: Session = Depends(get_db)) -> SymbolSchema:
    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")
    if not project.symbol_json:
        raise HTTPException(status_code=404, detail="No symbol has been generated yet -- run extraction first")
    return SymbolSchema(**project.symbol_json)


@router.put("/{project_id}/symbol", response_model=SymbolSchema)
def update_symbol(project_id: str, request: UpdateSymbolRequest, db: Session = Depends(get_db)) -> SymbolSchema:
    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")

    domain_model = request.symbol.to_domain()
    errors = domain_model.validate_no_duplicate_numbers()
    if errors:
        raise HTTPException(status_code=422, detail="; ".join(errors))

    if request.relayout:
        relayout(domain_model, reset_order=request.reset_order)

    schema = SymbolSchema.from_domain(domain_model)
    project.symbol_json = schema.model_dump(mode="json")
    project.reference = domain_model.component.reference or project.reference
    project.status = ProjectStatus.EDITED
    learning_store.record_save(db, project, project.symbol_json.get("pins", []))  # what did the person change vs the AI?
    db.commit()

    return schema
