"""The datasheet pane in the editor: page images and where the pin table / package drawing probably are."""

from __future__ import annotations

import os

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.db_models import Project
from app.services import datasheet_view as dv
from app.services import land_check, part_package

router = APIRouter(prefix="/api/projects", tags=["datasheet-view"])


def _path(db: Session, project_id: str) -> str:
    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")
    path = project.datasheet_path
    if not path or not os.path.isfile(path):
        raise HTTPException(status_code=404, detail="This project has no datasheet file")
    return path


@router.get("/{project_id}/datasheet/info")
def info(project_id: str, db: Session = Depends(get_db)) -> dict:
    path = _path(db, project_id)
    try:
        return dv.suggest_pages(path)
    except Exception as exc:  # a corrupt PDF must not 500 the editor
        raise HTTPException(status_code=422, detail=f"Could not read the datasheet: {exc}") from exc


@router.get("/{project_id}/datasheet/page/{index}.png")
def page_image(project_id: str, index: int, width: int = Query(900, ge=dv.MIN_WIDTH, le=dv.MAX_WIDTH), highlight: str = Query("", max_length=80), db: Session = Depends(get_db)) -> Response:
    path = _path(db, project_id)
    try:
        png = dv.render_page(path, index, width, highlight)
    except IndexError:
        raise HTTPException(status_code=404, detail="No such page")
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"Could not render the page: {exc}") from exc
    return Response(content=png, media_type="image/png", headers={"Cache-Control": "private, max-age=300"})


@router.get("/{project_id}/datasheet/land-check")
def land_check_route(project_id: str, page: int | None = Query(None, ge=0), db: Session = Depends(get_db)) -> dict:
    """Compare the part's footprint with the land pattern drawn on a datasheet page (or, without `page`, the best page).

    Geometry only, see services/land_check.py for what it can and cannot show."""
    path = _path(db, project_id)
    fp = part_package.footprint_of(db.get(Project, project_id).package_json)
    if fp is None:
        raise HTTPException(status_code=409, detail="Choose or generate a footprint first")
    try:
        return land_check.check_pdf(fp, path, page)
    except IndexError:
        raise HTTPException(status_code=404, detail="No such page")
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"Could not check the datasheet: {exc}") from exc
