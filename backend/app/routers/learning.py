"""Learning from corrections: accuracy summary, the lessons that feed prompts, dataset export, and 'forget'."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from fastapi.responses import PlainTextResponse
from sqlalchemy.orm import Session

from app.database import get_db
from app.services import learning_store

router = APIRouter(prefix="/api/learning", tags=["learning"])


@router.get("/summary")
def summary(db: Session = Depends(get_db)) -> dict:
    return learning_store.summary(db)


@router.get("/hints")
def preview_hints(part_number: str = Query(min_length=1, max_length=128), db: Session = Depends(get_db)) -> dict:
    """Exactly the text that would be added to the extraction prompt for this part."""
    return {"part_number": part_number, "hints": learning_store.hints_for(db, part_number)}


@router.get("/export")
def export(format: str = Query("jsonl", pattern="^(jsonl|csv)$"), db: Session = Depends(get_db)) -> PlainTextResponse:
    if format == "csv":
        body, media, name = learning_store.export_csv(db), "text/csv", "corrections.csv"
    else:
        body, media, name = learning_store.export_jsonl(db), "application/x-ndjson", "corrections.jsonl"
    return PlainTextResponse(body, media_type=media, headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.delete("")
def forget(db: Session = Depends(get_db)) -> dict:
    n = learning_store.forget_all(db)
    db.commit()
    return {"deleted_corrections": n}
