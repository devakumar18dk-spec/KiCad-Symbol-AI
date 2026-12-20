"""Design calculators (stateless).

  GET  /api/calculators            catalogue: id, title, category, standard, formula, inputs
  POST /api/calculators/{id}       {"values": {...}} -> list of outputs
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.services import calculators

router = APIRouter(prefix="/api/calculators", tags=["calculators"])


class RunRequest(BaseModel):
    values: dict[str, float | str] = Field(default_factory=dict)


class Output(BaseModel):
    label: str
    value: float | int | str
    unit: str
    status: str | None
    note: str


@router.get("")
def catalogue() -> dict:
    return {"categories": calculators.CATEGORIES, "calculators": calculators.catalog()}


@router.post("/{calc_id}", response_model=list[Output])
def run(calc_id: str, req: RunRequest) -> list[dict]:
    if calc_id not in calculators.BY_ID:
        raise HTTPException(status_code=404, detail=f"unknown calculator '{calc_id}'")
    try:
        return calculators.run(calc_id, req.values)
    except calculators.CalcError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
