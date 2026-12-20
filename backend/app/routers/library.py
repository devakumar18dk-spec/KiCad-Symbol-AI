"""Part library: browse/search saved parts, tag them, re-download any format without re-running AI.
Downloads are generated from the saved symbol each time, so they always match the latest edits."""

from __future__ import annotations

import io
import zipfile

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.db_models import Project
from app.models.schemas import SymbolSchema
from app.services import library as lib
from app.services.export_formats import EXPORT_FORMATS, generate_text, get_format
from app.services.part_package import footprint_of

router = APIRouter(prefix="/api/library", tags=["library"])


class LibraryItem(BaseModel):
    id: str
    part_number: str
    component: str
    description: str
    manufacturer: str
    status: str
    tags: list[str]
    pin_count: int
    unit_count: int
    has_symbol: bool
    formats: list[str]
    created_at: str
    updated_at: str


class LibraryPage(BaseModel):
    total: int
    items: list[LibraryItem]


class TagCount(BaseModel):
    tag: str
    count: int


class TagsRequest(BaseModel):
    tags: list[str] = Field(max_length=100)


def _item(r: lib.LibraryRecord) -> LibraryItem:
    return LibraryItem(
        id=r.id, part_number=r.part_number, component=r.component, description=r.description,
        manufacturer=r.manufacturer, status=r.status, tags=r.tags, pin_count=r.pin_count,
        unit_count=r.unit_count, has_symbol=r.has_symbol,
        formats=list(EXPORT_FORMATS) if r.has_symbol else [],
        created_at=r.created_at.isoformat(), updated_at=r.updated_at.isoformat(),
    )


def _records(db: Session) -> list[lib.LibraryRecord]:
    return [lib.record_from_project(p) for p in db.query(Project).all()]


@router.get("", response_model=LibraryPage)
def browse(
    q: str = Query("", max_length=200),
    tag: str | None = Query(None, max_length=64),
    status: str | None = Query(None, max_length=32),
    sort: str = Query("recent"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
) -> LibraryPage:
    try:
        found = lib.search(_records(db), q, tag, status, sort)
    except lib.LibraryError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return LibraryPage(total=len(found), items=[_item(r) for r in found[offset : offset + limit]])


@router.get("/tags", response_model=list[TagCount])
def tags(db: Session = Depends(get_db)) -> list[TagCount]:
    return [TagCount(tag=t, count=c) for t, c in lib.tag_counts(_records(db))]


@router.put("/{project_id}/tags", response_model=LibraryItem)
def set_tags(project_id: str, request: TagsRequest, db: Session = Depends(get_db)) -> LibraryItem:
    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Part not found")
    try:
        project.tags_json = lib.normalize_tags(request.tags)
    except lib.LibraryError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    db.commit()
    return _item(lib.record_from_project(project))


def _generate(project: Project, key: str) -> tuple[str, str, str]:
    """(filename, text, extension). Raises HTTPException on a bad format / unfinished part."""
    try:
        fmt = get_format(key)
    except KeyError as exc:
        raise HTTPException(status_code=422, detail=str(exc.args[0])) from exc
    if not project.symbol_json:
        raise HTTPException(status_code=422, detail="This part has no symbol yet -- finish extraction first")
    model = SymbolSchema(**project.symbol_json).to_domain()
    try:
        text = generate_text(fmt, model, footprint_of(project.package_json))
    except fmt.error_type as exc:
        raise HTTPException(status_code=422, detail=f"Symbol is not ready to export: {exc}") from exc
    return f"{fmt.sanitize(project.part_number)}.{fmt.extension}", text, fmt.extension


@router.get("/{project_id}/download")
def download(project_id: str, format: str = Query("kicad"), db: Session = Depends(get_db)) -> Response:
    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Part not found")
    filename, text, _ = _generate(project, format)
    return Response(content=text.encode("utf-8"), media_type="application/octet-stream",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@router.get("/{project_id}/download-all")
def download_all(project_id: str, db: Session = Depends(get_db)) -> Response:
    """Every format in one zip (formats that fail for this part are listed in SKIPPED.txt)."""
    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Part not found")
    buf = io.BytesIO()
    skipped: list[str] = []
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for key in EXPORT_FORMATS:
            try:
                filename, text, ext = _generate(project, key)
            except HTTPException as exc:
                skipped.append(f"{key}: {exc.detail}")
                continue
            z.writestr(f"{key}/{filename}", text)
        if skipped:
            z.writestr("SKIPPED.txt", "\n".join(skipped) + "\n")
    if len(skipped) == len(EXPORT_FORMATS):
        raise HTTPException(status_code=422, detail="; ".join(skipped))
    name = get_format("kicad").sanitize(project.part_number)
    return Response(content=buf.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{name}-library.zip"'})
