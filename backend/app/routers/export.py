"""Generates and serves exported symbol/library files. Export is a separate
step from download (POST generates+persists, GET streams the file) so the
frontend can show a preview of the generated text before the browser's
download dialog fires.

Formats are chosen with ?format=kicad (default) or ?format=eagle -- see
app/services/export_formats.py."""

from __future__ import annotations

import os

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse, Response
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.models.db_models import Project, ProjectStatus
from app.models.schemas import ExportResponse, SymbolSchema
from app.services.export_formats import DEFAULT_FORMAT, EXPORT_FORMATS, generate_text, get_format
from app.services import export_center
from app.services import part_package
from app.services.part_package import footprint_of

router = APIRouter(prefix="/api/projects", tags=["export"])


class ExportResult(ExportResponse):
    """ExportResponse plus the format used. `kicad_sym_text` is kept (empty
    for non-KiCad formats) so older frontends keep working; `file_text` always
    holds the generated text."""

    format: str = DEFAULT_FORMAT
    file_text: str = ""


def _resolve_format(key: str):
    try:
        return get_format(key)
    except KeyError as exc:
        raise HTTPException(status_code=422, detail=str(exc.args[0])) from exc


def _output_path(project: Project, fmt) -> str:
    settings = get_settings()
    filename = f"{fmt.sanitize(project.part_number)}.{fmt.extension}"
    return os.path.join(settings.outputs_dir, project.id, filename)


@router.post("/{project_id}/export", response_model=ExportResult)
def export_symbol(
    project_id: str,
    format: str = Query(DEFAULT_FORMAT, description=f"One of: {', '.join(EXPORT_FORMATS)}"),
    db: Session = Depends(get_db),
) -> ExportResult:
    fmt = _resolve_format(format)
    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")
    if not project.symbol_json:
        raise HTTPException(status_code=422, detail="No symbol to export yet -- run extraction (and verify pins) first")

    domain_model = SymbolSchema(**project.symbol_json).to_domain()

    try:
        text = generate_text(fmt, domain_model, footprint_of(project.package_json))
    except fmt.error_type as exc:
        raise HTTPException(status_code=422, detail=f"Symbol is not ready to export: {exc}") from exc

    output_path = _output_path(project, fmt)
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(text)

    project.exported_file_path = output_path
    project.status = ProjectStatus.EXPORTED
    db.commit()

    return ExportResult(
        filename=os.path.basename(output_path),
        download_url=f"/api/projects/{project.id}/export/download?format={fmt.key}",
        pin_count=len(domain_model.pins),
        kicad_sym_text=text if fmt.key == "kicad" else "",
        format=fmt.key,
        file_text=text,
    )


@router.get("/{project_id}/export/download")
def download_symbol(
    project_id: str,
    format: str | None = Query(None, description="Which exported format to download; default = most recent export"),
    db: Session = Depends(get_db),
) -> FileResponse:
    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")

    path = project.exported_file_path
    if format:
        path = _output_path(project, _resolve_format(format))
    if not path or not os.path.isfile(path):
        raise HTTPException(status_code=404, detail="No exported file found -- call export before downloading")

    return FileResponse(path=path, filename=os.path.basename(path), media_type="application/octet-stream")


# ---------------------------------------------------------------- export center (per-EDA bundles)

def _center_inputs(project_id: str, db: Session):
    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")
    if not project.symbol_json:
        raise HTTPException(status_code=422, detail="No symbol to export yet -- run extraction (and verify pins) first")
    model = SymbolSchema(**project.symbol_json).to_domain()
    return project, model, footprint_of(project.package_json)


def _stored_model(project: Project, fp):
    """(bytes, file name, Placement, note) for the project's stored 3D model, or None. KiCad bundles only."""
    from app.routers import package as pkg
    data = project.package_json or {}
    meta = data.get("model")
    if fp is None or not meta:
        return None
    path = pkg._model_path(project, data)
    if not path or not os.path.isfile(path):
        return None
    with open(path, "rb") as f:
        blob = f.read()
    try:
        fname = part_package.model_file_name(project.part_number, meta.get("stored_as", "model.step"))
    except part_package.PackageError:
        return None
    note = "generated from the footprint" if meta.get("generated") else "uploaded model"
    if meta.get("generated") and meta.get("spec_key") != pkg._spec_key(data):
        note += " (out of date: footprint changed since)"
    return blob, fname, pkg._placement(data), note


@router.get("/{project_id}/export/center")
def export_center_manifest(project_id: str, db: Session = Depends(get_db)) -> dict:
    project, model, fp = _center_inputs(project_id, db)
    return {"part_number": project.part_number, "footprint": fp.name if fp else None,
            "tools": export_center.manifest(project.part_number, model, fp, _stored_model(project, fp))}


def _center_files(project_id: str, key: str, db: Session):
    if key not in export_center.META:
        raise HTTPException(status_code=422, detail=f"Unknown tool '{key}'. Choose one of: {', '.join(export_center.META)}")
    project, model, fp = _center_inputs(project_id, db)
    fmt = EXPORT_FORMATS[key]
    try:
        return project, export_center.build_files(key, project.part_number, model, fp, _stored_model(project, fp))
    except fmt.error_type as exc:
        raise HTTPException(status_code=422, detail=f"Symbol is not ready to export: {exc}") from exc


@router.get("/{project_id}/export/center/{key}/bundle")
def export_center_bundle(project_id: str, key: str, db: Session = Depends(get_db)) -> Response:
    project, files = _center_files(project_id, key, db)
    name = f"{EXPORT_FORMATS[key].sanitize(project.part_number)}_{key}_bundle.zip"
    return Response(export_center.bundle_zip(files), media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/{project_id}/export/center/{key}/file")
def export_center_file(project_id: str, key: str, name: str = Query(...), db: Session = Depends(get_db)) -> Response:
    _, files = _center_files(project_id, key, db)
    match = next((f for f in files if f.name == name), None)
    if match is None:
        raise HTTPException(status_code=404, detail=f"No file '{name}' in the {key} bundle")
    return Response(match.payload, media_type="application/octet-stream",
                    headers={"Content-Disposition": f'attachment; filename="{match.name.rsplit("/", 1)[-1]}"'})
