"""Part package API: footprint choice + 3D model per saved part, and one linked KiCad-ready download.

  GET    /api/package/{id}              status: footprint, model, fit report, symbol<->footprint consistency
  PUT    /api/package/{id}/footprint    set / clear the footprint spec
  POST   /api/package/{id}/model        upload a STEP/VRML (validated and measured)
  PUT    /api/package/{id}/placement    offset / scale / rotate, or auto_align
  DELETE /api/package/{id}/model        remove the model
  GET    /api/package/{id}/download     zip: symbol + footprint + 3D, linked
"""

from __future__ import annotations

import copy
import hashlib
import json
import io
import os
import shutil
import zipfile
from dataclasses import asdict

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.models.db_models import Project
from app.models.schemas import SymbolSchema
from app.routers.footprints import FootprintRequest
from app.services import model3d, model_builder, part_package
from app.services import package_reader, pdf_service
from app.services.footprint_generator import FootprintError, FootprintSpec, build_footprint
from app.services.vision_providers import manager as vision_manager

router = APIRouter(prefix="/api/package", tags=["package"])

Vec3 = tuple[float, float, float]


class PlacementIn(BaseModel):
    offset: Vec3 | None = None
    scale: Vec3 | None = None
    rotate: Vec3 | None = None
    auto_align: bool = False


class FootprintIn(BaseModel):
    spec: FootprintRequest | None = None  # null clears it


class PackageStatus(BaseModel):
    has_symbol: bool
    footprint: dict | None
    footprint_name: str | None
    model: dict | None
    placement: dict
    fit: dict | None
    consistency: dict | None
    warnings: list[str]
    ready: bool
    model_stale: bool = False  # a generated 3D model that no longer matches the footprint


def _project(db: Session, project_id: str) -> Project:
    p = db.get(Project, project_id)
    if p is None:
        raise HTTPException(status_code=404, detail="Part not found")
    return p


def _data(p: Project) -> dict:
    return copy.deepcopy(p.package_json or {})  # deep: mutating nested dicts in place would hide the change from SQLAlchemy


def _save(db: Session, p: Project, data: dict) -> None:
    p.package_json = data  # reassign: SQLAlchemy does not track in-place JSON edits
    db.commit()


def _model_dir(project_id: str) -> str:
    return os.path.join(get_settings().outputs_dir, "models", project_id)


def _model_path(p: Project, data: dict) -> str | None:
    m = data.get("model")
    return os.path.join(_model_dir(p.id), m["stored_as"]) if m else None


def _spec(data: dict) -> FootprintSpec | None:
    raw = data.get("footprint")
    return FootprintSpec(**raw) if raw else None


def _placement(data: dict) -> part_package.Placement:
    pl = data.get("placement") or {}
    d = part_package.Placement()
    return part_package.Placement(tuple(pl.get("offset", d.offset)), tuple(pl.get("scale", d.scale)), tuple(pl.get("rotate", d.rotate)))


def _spec_key(data: dict) -> str:
    return hashlib.sha1(json.dumps(data.get("footprint") or {}, sort_keys=True).encode()).hexdigest()[:16]


def _extent(fp) -> model3d.Extent:
    xs, ys = [p.x for p in fp.pads], [p.y for p in fp.pads]
    return model3d.Extent(fp.courtyard, ((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2))


def _info_from_meta(meta: dict) -> model3d.ModelInfo:
    return model3d.ModelInfo(kind=meta["kind"], size=meta["size"], bbox_mm=tuple(meta["bbox_mm"]) if meta.get("bbox_mm") else None,
                             unit=meta.get("unit", "mm"), warnings=list(meta.get("warnings", [])))


def _status(p: Project) -> PackageStatus:
    data = _data(p)
    sym = SymbolSchema(**p.symbol_json).to_domain() if p.symbol_json else None
    spec = _spec(data)
    fp = build_footprint(spec) if spec else None
    meta = data.get("model")
    fit = consistency = None
    warnings: list[str] = list(fp.warnings) if fp else []
    if fp and sym:
        c = part_package.check_consistency(sym, fp)
        consistency = asdict(c)
        warnings += c.messages
    if fp and meta:
        report = model3d.check_fit(_info_from_meta(meta), _extent(fp))
        fit = asdict(report)
        warnings += report.messages
    if meta:
        warnings += meta.get("warnings", [])
    stale = bool(meta and meta.get("generated") and spec is not None and meta.get("spec_key") != _spec_key(data))
    if stale:
        warnings.append("The 3D model was generated from an earlier footprint: regenerate it so it matches the pads.")
    return PackageStatus(
        model_stale=stale, has_symbol=sym is not None, footprint=data.get("footprint"), footprint_name=fp.name if fp else None,
        model=meta, placement=asdict(_placement(data)), fit=fit, consistency=consistency, warnings=warnings,
        ready=sym is not None and fp is not None and (consistency is None or consistency["ok"]),
    )


@router.get("/{project_id}", response_model=PackageStatus)
def status(project_id: str, db: Session = Depends(get_db)) -> PackageStatus:
    return _status(_project(db, project_id))


@router.put("/{project_id}/footprint", response_model=PackageStatus)
def set_footprint(project_id: str, body: FootprintIn, db: Session = Depends(get_db)) -> PackageStatus:
    p = _project(db, project_id)
    data = _data(p)
    if body.spec is None:
        data.pop("footprint", None)
    else:
        spec = FootprintSpec(**body.spec.model_dump())
        try:
            build_footprint(spec)
        except FootprintError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        data["footprint"] = {k: v for k, v in asdict(spec).items() if v is not None}
    _save(db, p, data)
    return _status(p)


READ_LIMIT = 90_000   # deterministic table reading is not bound by the AI text budget


def _read(p: Project):
    """(Reading, symbol pin count, text) for a project's datasheet. Raises 422 with a plain reason."""
    if not p.symbol_json:
        raise HTTPException(status_code=422, detail="This part has no symbol yet, so its pin count is unknown")
    if not p.datasheet_path or not os.path.isfile(p.datasheet_path):
        raise HTTPException(status_code=422, detail="This part has no datasheet PDF to read the package from")
    pins = len({str(x.get("number")) for x in (p.symbol_json.get("pins") or [])})
    try:
        pages = pdf_service.extract_text_per_page(p.datasheet_path)
    except pdf_service.PdfServiceError as exc:
        raise HTTPException(status_code=422, detail=f"Could not read the datasheet: {exc}") from exc
    text = package_reader.package_text(pages, limit=READ_LIMIT, top=6) or "\n".join(pages)[:READ_LIMIT]
    reference = str(p.symbol_json.get("reference") or "")
    result = package_reader.read_package(p.part_number, pins, text, reference=reference,
                                         ask=lambda system, user: vision_manager.complete_text(system, user))
    return result, pins, text


@router.post("/{project_id}/read-footprint")
def read_footprint(project_id: str, db: Session = Depends(get_db)) -> dict:
    """Suggest footprint specs from the datasheet's package text (deterministic tables + verified AI reading). Applies nothing."""
    result, pins, _text = _read(_project(db, project_id))
    return {**result.as_dict(), "pin_count": pins}


class AutoIn(BaseModel):
    index: int | None = None   # apply this candidate (from an earlier needs-choice answer) instead of auto-selecting


@router.post("/{project_id}/auto-footprint")
def auto_footprint(project_id: str, body: AutoIn | None = None, db: Session = Depends(get_db)) -> dict:
    """One click: read the datasheet, pick the package when the evidence settles it, generate the footprint and save it.

    applied=false means a real choice remains (several packages fit, or nothing matched): `candidates` lists them and the
    caller can POST again with {"index": n}. Nothing is saved in that case."""
    p = _project(db, project_id)
    result, pins, text = _read(p)
    reasons: list[str]
    if body is not None and body.index is not None:
        if not 0 <= body.index < len(result.candidates):
            raise HTTPException(status_code=422, detail="No such candidate")
        chosen, reasons = body.index, ["chosen by you"]
    else:
        chosen, reasons = package_reader.select_candidate(result, p.part_number, text)
    out = {**result.as_dict(), "pin_count": pins, "reasons": reasons, "selected": chosen, "applied": False}
    if chosen is None:
        return out
    cand = result.candidates[chosen]
    spec = FootprintSpec(**cand.spec)
    try:
        fp = build_footprint(spec)
    except FootprintError as exc:   # read_package only offers buildable specs, but never trust that blindly
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    data = _data(p)
    data["footprint"] = {k: v for k, v in asdict(spec).items() if v is not None}
    _save(db, p, data)
    out.update(applied=True, footprint_name=fp.name, footprint_warnings=fp.warnings,
               calc={k: fp.calc[k] for k in ("source", "reference", "zmax", "gmin", "xmax")} if fp.calc else None)
    return out


@router.post("/{project_id}/model", response_model=PackageStatus)
async def upload_model(project_id: str, file: UploadFile = File(...), db: Session = Depends(get_db)) -> PackageStatus:
    p = _project(db, project_id)
    raw = await file.read(model3d.MAX_MODEL_BYTES + 1)
    name = file.filename or "model.step"
    try:
        info = model3d.analyze_model(raw, name)
        stored = part_package.model_file_name(p.part_number, name)
    except (model3d.ModelError, part_package.PackageError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    data = _data(p)
    directory = _model_dir(p.id)
    shutil.rmtree(directory, ignore_errors=True)  # one model per part
    os.makedirs(directory, exist_ok=True)
    with open(os.path.join(directory, stored), "wb") as f:
        f.write(raw)
    data["model"] = {"original_name": os.path.basename(name)[:128], "stored_as": stored, "kind": info.kind, "size": info.size, "unit": info.unit,
                     "bbox_mm": list(info.bbox_mm) if info.bbox_mm else None, "entities": info.entities, "warnings": info.warnings}
    data["placement"] = asdict(part_package.Placement())  # a new model starts unplaced
    _save(db, p, data)
    return _status(p)


@router.put("/{project_id}/placement", response_model=PackageStatus)
def set_placement(project_id: str, body: PlacementIn, db: Session = Depends(get_db)) -> PackageStatus:
    p = _project(db, project_id)
    data = _data(p)
    if not data.get("model"):
        raise HTTPException(status_code=422, detail="Upload a 3D model first")
    pl = data.get("placement") or asdict(part_package.Placement())
    if body.auto_align and data["model"].get("generated"):
        pl["offset"] = [0.0, 0.0, 0.0]  # built on the footprint origin with the board top at z = 0 (through-hole pins go below it on purpose)
    elif body.auto_align:
        spec = _spec(data)
        if spec is None:
            raise HTTPException(status_code=422, detail="Choose a footprint before auto-aligning")
        report = model3d.check_fit(_info_from_meta(data["model"]), _extent(build_footprint(spec)))
        if report.suggested_offset is None:
            raise HTTPException(status_code=422, detail="This model has no size information, so it cannot be aligned automatically. Enter the offset by hand.")
        pl["offset"] = list(report.suggested_offset)
    for key in ("offset", "scale", "rotate"):
        value = getattr(body, key)
        if value is not None:
            pl[key] = list(value)
    if any(s == 0 for s in pl["scale"]) or any(abs(v) > 1e4 for k in ("offset", "scale", "rotate") for v in pl[k]):
        raise HTTPException(status_code=422, detail="Scale cannot be 0 and values must be reasonable (under 10000)")
    data["placement"] = pl
    _save(db, p, data)
    return _status(p)


@router.delete("/{project_id}/model", response_model=PackageStatus)
def delete_model(project_id: str, db: Session = Depends(get_db)) -> PackageStatus:
    p = _project(db, project_id)
    data = _data(p)
    data.pop("model", None)
    data.pop("placement", None)
    shutil.rmtree(_model_dir(p.id), ignore_errors=True)
    _save(db, p, data)
    return _status(p)


@router.get("/{project_id}/download")
def download(project_id: str, db: Session = Depends(get_db)) -> Response:
    p = _project(db, project_id)
    if not p.symbol_json:
        raise HTTPException(status_code=422, detail="This part has no symbol yet -- finish extraction first")
    data = _data(p)
    spec = _spec(data)
    if spec is None:
        raise HTTPException(status_code=422, detail="Choose a footprint first -- a package needs symbol + footprint")
    model = None
    path = _model_path(p, data)
    if path:
        if not os.path.isfile(path):
            raise HTTPException(status_code=410, detail="The stored 3D model file is missing; upload it again")
        with open(path, "rb") as f:
            model = (f.read(), data["model"]["stored_as"])
    try:
        files, _ = part_package.build_package(p.part_number, SymbolSchema(**p.symbol_json).to_domain(), spec, model, _placement(data))
    except (part_package.PackageError, model3d.ModelError, FootprintError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, content in sorted(files.items()):
            z.writestr(name, content)
    safe = part_package.safe_name(p.part_number)
    return Response(content=buf.getvalue(), media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="{safe}-package.zip"'})


@router.get("/{project_id}/model/preview")
def preview_model(project_id: str, db: Session = Depends(get_db)) -> dict:
    """The 3D model the footprint would get, as triangles for the browser (built live, nothing is stored)."""
    p = _project(db, project_id)
    spec = _spec(_data(p))
    if spec is None:
        raise HTTPException(status_code=422, detail="Choose a footprint first: the 3D model is built from it")
    try:
        return model_builder.preview_json(model_builder.build_model(build_footprint(spec)))
    except (model_builder.ModelBuildError, FootprintError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/{project_id}/generate-model", response_model=PackageStatus)
def generate_model(project_id: str, db: Session = Depends(get_db)) -> PackageStatus:
    """Build the 3D model from the footprint, save it as the part's STEP file (replacing any model) and place it."""
    p = _project(db, project_id)
    data = _data(p)
    spec = _spec(data)
    if spec is None:
        raise HTTPException(status_code=422, detail="Choose a footprint first: the 3D model is built from it")
    try:
        fp = build_footprint(spec)
        model = model_builder.build_model(fp)
        raw = model_builder.to_step(model, part_package.safe_name(p.part_number))
        info = model3d.analyze_model(raw, "model.step")  # never store something our own checker rejects
        stored = part_package.model_file_name(p.part_number, "model.step")
    except (model_builder.ModelBuildError, FootprintError, model3d.ModelError, part_package.PackageError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    directory = _model_dir(p.id)
    shutil.rmtree(directory, ignore_errors=True)
    os.makedirs(directory, exist_ok=True)
    with open(os.path.join(directory, stored), "wb") as f:
        f.write(raw)
    data["model"] = {"original_name": f"{fp.name}.step", "stored_as": stored, "kind": "step", "size": info.size, "unit": info.unit,
                     "bbox_mm": list(info.bbox_mm) if info.bbox_mm else None, "entities": info.entities,
                     "warnings": info.warnings + model.warnings, "generated": True, "spec_key": _spec_key(data), "notes": model.notes}
    data["placement"] = asdict(part_package.Placement())  # built on the footprint origin, board top at z = 0
    _save(db, p, data)
    return _status(p)
