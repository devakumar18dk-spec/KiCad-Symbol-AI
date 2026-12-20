"""One-click sample part (no AI call). See app.services.demo_sample."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.services.demo_sample import build_sample

router = APIRouter(prefix="/api/demo", tags=["demo"])


@router.post("/sample")
def create_sample(db: Session = Depends(get_db)) -> dict:
    project = build_sample(db, get_settings().uploads_dir)
    return {"project_id": project.id, "part_number": project.part_number}
