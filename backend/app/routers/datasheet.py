"""Datasheet auto-fetch. POST finds + verifies a datasheet for a part number and keeps the PDF under a
random token; GET hands it back so the browser can drop it into the normal upload form (the upload
flow itself is unchanged, and the user can always replace it with their own PDF)."""

from __future__ import annotations

import os
import re
import time
import uuid

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from app.config import get_settings
from app.services import datasheet_fetcher as fetcher

router = APIRouter(prefix="/api/datasheet", tags=["datasheet"])

KEEP_SECONDS = 24 * 3600
_TOKEN = re.compile(r"^[0-9a-f]{32}$")


class FetchRequest(BaseModel):
    part_number: str = Field(min_length=1, max_length=128)


class FetchResponse(BaseModel):
    found: bool
    part_number: str
    token: str = ""
    url: str = ""
    source: str = ""
    pages: int = 0
    matched: str = ""
    size: int = 0
    note: str = ""
    tried: list[str] = Field(default_factory=list)


def _dir() -> str:
    path = os.path.join(get_settings().outputs_dir, "fetched")
    os.makedirs(path, exist_ok=True)
    return path


def _cleanup(directory: str, now: float | None = None) -> None:
    now = time.time() if now is None else now
    for name in os.listdir(directory):
        full = os.path.join(directory, name)
        try:
            if name.endswith(".pdf") and now - os.path.getmtime(full) > KEEP_SECONDS:
                os.remove(full)
        except OSError:
            pass


@router.post("/fetch", response_model=FetchResponse)
def fetch(request: FetchRequest) -> FetchResponse:
    try:
        result = fetcher.fetch_datasheet(request.part_number)
    except fetcher.FetchError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    directory = _dir()
    _cleanup(directory)
    token = ""
    if result.found:
        token = uuid.uuid4().hex
        with open(os.path.join(directory, f"{token}.pdf"), "wb") as f:
            f.write(result.pdf)
    return FetchResponse(found=result.found, part_number=result.part_number, token=token, url=result.url,
                         source=result.source, pages=result.pages, matched=result.matched, size=len(result.pdf),
                         note=result.note, tried=result.tried[:30])


@router.get("/fetched/{token}")
def fetched(token: str) -> FileResponse:
    if not _TOKEN.match(token):  # also blocks any path trickery
        raise HTTPException(status_code=404, detail="Datasheet not found")
    path = os.path.join(_dir(), f"{token}.pdf")
    if not os.path.isfile(path):
        raise HTTPException(status_code=404, detail="Datasheet not found (it may have expired); fetch it again")
    return FileResponse(path, media_type="application/pdf", filename="datasheet.pdf")
