"""FastAPI app entrypoint. Run with:
    uvicorn app.main:app --reload --port 8000
(from the backend/ directory, with the virtualenv active)."""

from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from app.database import init_db
from app.auth_guard import AuthGuard
from app.services import access as _access
from app.routers import audit, datasheet_view, part_sheet, demo, batch, export, extraction, footprints, providers, selfcheck, symbol, units, upload, library, datasheet, package, learning, plugin, auth as auth_router, review, calculators as calculators_router

logging.basicConfig(level=logging.INFO)

settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    os.makedirs(settings.uploads_dir, exist_ok=True)
    os.makedirs(settings.outputs_dir, exist_ok=True)
    init_db()
    _access.install()
    yield


app = FastAPI(
    title=settings.app_name,
    description="Generates KiCad schematic symbols from datasheets, with a human verification step.",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(AuthGuard)  # innermost: runs after CORS so error responses still carry CORS headers
app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.frontend_origin],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(upload.router)
app.include_router(extraction.router)
app.include_router(symbol.router)
app.include_router(export.router)
app.include_router(providers.router)
app.include_router(footprints.router)
app.include_router(calculators_router.router)
app.include_router(batch.router)


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok", "service": settings.app_name}
app.include_router(selfcheck.router)
app.include_router(units.router)
app.include_router(library.router)
app.include_router(datasheet.router)
app.include_router(package.router)
app.include_router(audit.router)
app.include_router(learning.router)
app.include_router(plugin.router)
app.include_router(demo.router)
app.include_router(datasheet_view.router)
app.include_router(part_sheet.router)
app.include_router(auth_router.router)
app.include_router(review.router)
