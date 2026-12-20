"""Upload validation/saving helpers. Kept out of the router so the router
stays a thin HTTP adapter."""

from __future__ import annotations

import os
import shutil

from fastapi import UploadFile

ALLOWED_IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}
ALLOWED_PDF_EXTENSIONS = {".pdf"}


class UploadValidationError(ValueError):
    pass


def _extension(filename: str) -> str:
    return os.path.splitext(filename or "")[1].lower()


def _size_of(upload_file: UploadFile) -> int:
    """Return the file size in bytes without assuming Starlette's optional
    `.size` attribute is populated (it isn't always, depending on how the
    multipart body was parsed)."""
    if upload_file.size is not None:
        return upload_file.size
    current = upload_file.file.tell()
    upload_file.file.seek(0, os.SEEK_END)
    size = upload_file.file.tell()
    upload_file.file.seek(current)
    return size


def validate_pdf(upload_file: UploadFile, max_size_mb: int) -> None:
    if _extension(upload_file.filename) not in ALLOWED_PDF_EXTENSIONS:
        raise UploadValidationError(
            f"'{upload_file.filename}' is not a PDF. Please upload the datasheet as a .pdf file."
        )
    size_mb = _size_of(upload_file) / (1024 * 1024)
    if size_mb > max_size_mb:
        raise UploadValidationError(f"'{upload_file.filename}' is {size_mb:.1f}MB, which exceeds the {max_size_mb}MB limit.")


def validate_image(upload_file: UploadFile, max_size_mb: int) -> None:
    if _extension(upload_file.filename) not in ALLOWED_IMAGE_EXTENSIONS:
        raise UploadValidationError(
            f"'{upload_file.filename}' must be one of: {', '.join(sorted(ALLOWED_IMAGE_EXTENSIONS))}"
        )
    size_mb = _size_of(upload_file) / (1024 * 1024)
    if size_mb > max_size_mb:
        raise UploadValidationError(f"'{upload_file.filename}' is {size_mb:.1f}MB, which exceeds the {max_size_mb}MB limit.")


def save_upload_file(upload_file: UploadFile, dest_path: str) -> str:
    os.makedirs(os.path.dirname(dest_path), exist_ok=True)
    upload_file.file.seek(0)
    with open(dest_path, "wb") as out_file:
        shutil.copyfileobj(upload_file.file, out_file)
    return dest_path
