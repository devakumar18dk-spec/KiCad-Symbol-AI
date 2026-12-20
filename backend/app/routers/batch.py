"""Batch library download: many extracted projects -> one zip.

The queue itself (upload + extract, one part at a time, with per-part status) is
driven by the frontend using the existing /api/projects endpoints; this endpoint is
the final 'assemble the library' step. Stateless: no new DB tables."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.db_models import Project
from app.services.batch_library import BatchError, BatchItem, build_library_zip

router = APIRouter(prefix="/api/batch", tags=["batch"])


class LibraryRequest(BaseModel):
    project_ids: list[str] = Field(min_length=1, max_length=200)
    formats: list[str] = Field(default_factory=lambda: ["kicad"])
    footprint_family: str | None = None


@router.post("/library")
def build_library(req: LibraryRequest, db: Session = Depends(get_db)) -> Response:
    items = []
    for pid in req.project_ids:
        p = db.get(Project, pid)
        if p is None:
            items.append(BatchItem(pid, f"(unknown project {pid})", None))
        else:
            items.append(BatchItem(p.id, p.part_number, p.symbol_json))
    try:
        data, manifest = build_library_zip(items, req.formats, req.footprint_family)
    except BatchError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    c = manifest["counts"]
    return Response(
        content=data,
        media_type="application/zip",
        headers={
            "Content-Disposition": 'attachment; filename="kicad-symbol-ai-library.zip"',
            "X-Library-Counts": f"ok={c['ok']};skipped={c['skipped']};failed={c['failed']}",
        },
    )
