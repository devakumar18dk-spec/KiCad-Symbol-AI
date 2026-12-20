"""Project creation and lookup. Thin HTTP layer only -- validation lives in
app.utils.file_utils, persistence is plain SQLAlchemy against db_models."""

from __future__ import annotations

import os
import shutil

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.services import learning_store
from app.models.db_models import Project, ProjectStatus
from app.models.schemas import ProjectSchema, UploadResponse
from app.utils.file_utils import UploadValidationError, save_upload_file, validate_image, validate_pdf

router = APIRouter(prefix="/api/projects", tags=["projects"])


def _to_project_schema(project: Project) -> ProjectSchema:
    return ProjectSchema(
        id=project.id,
        part_number=project.part_number,
        reference=project.reference,
        status=project.status,
        has_datasheet=bool(project.datasheet_path),
        image_count=len(project.image_paths or []),
        warnings=project.warnings_json or [],
        provider_usage=project.provider_usage_json or {},
        extraction_stats=project.extraction_stats_json or {},
        created_at=project.created_at,
        updated_at=project.updated_at,
    )


@router.post("", response_model=UploadResponse)
async def create_project(
    part_number: str = Form(..., min_length=1, max_length=128),
    reference: str = Form("U", max_length=8),
    datasheet: UploadFile = File(...),
    images: list[UploadFile] = File(...),
    db: Session = Depends(get_db),
) -> UploadResponse:
    settings = get_settings()

    if not (settings.min_images_per_project <= len(images) <= settings.max_images_per_project):
        raise HTTPException(
            status_code=422,
            detail=(
                f"Upload between {settings.min_images_per_project} and "
                f"{settings.max_images_per_project} pinout images (got {len(images)})."
            ),
        )

    try:
        validate_pdf(datasheet, settings.max_pdf_size_mb)
        for image in images:
            validate_image(image, settings.max_image_size_mb)
    except UploadValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    project = Project(part_number=part_number.strip(), reference=reference.strip() or "U")
    db.add(project)
    db.flush()  # populate project.id before we use it in the file path

    project_dir = os.path.join(settings.uploads_dir, project.id)
    datasheet_ext = os.path.splitext(datasheet.filename)[1].lower()
    datasheet_path = save_upload_file(datasheet, os.path.join(project_dir, f"datasheet{datasheet_ext}"))

    image_paths = []
    for index, image in enumerate(images):
        ext = os.path.splitext(image.filename)[1].lower()
        image_path = save_upload_file(image, os.path.join(project_dir, f"pinout_{index + 1}{ext}"))
        image_paths.append(image_path)

    project.datasheet_path = datasheet_path
    project.image_paths = image_paths
    project.status = ProjectStatus.UPLOADED

    db.commit()
    db.refresh(project)

    return UploadResponse(project=_to_project_schema(project), message="Files uploaded. Ready to extract pin data.")


@router.get("", response_model=list[ProjectSchema])
def list_projects(db: Session = Depends(get_db)) -> list[ProjectSchema]:
    projects = db.query(Project).order_by(Project.created_at.desc()).all()
    return [_to_project_schema(p) for p in projects]


@router.get("/{project_id}", response_model=ProjectSchema)
def get_project(project_id: str, db: Session = Depends(get_db)) -> ProjectSchema:
    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")
    return _to_project_schema(project)


@router.delete("/{project_id}", status_code=204)
def delete_project(project_id: str, db: Session = Depends(get_db)) -> None:
    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")

    settings = get_settings()
    project_dir = os.path.join(settings.uploads_dir, project.id)
    if os.path.isdir(project_dir):
        shutil.rmtree(project_dir, ignore_errors=True)
    shutil.rmtree(os.path.join(settings.outputs_dir, "models", project.id), ignore_errors=True)  # Step 10 3D model

    learning_store.forget_project(db, project.id)
    db.delete(project)
    db.commit()
