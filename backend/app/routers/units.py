"""Stateless unit-split suggestions for the editor (nothing is stored)."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.models.domain import PinType
from app.services.unit_planner import PinInfo, PlanError, STRATEGIES, plan_units

router = APIRouter(prefix="/api/units", tags=["units"])


class PinIn(BaseModel):
    number: str = Field(min_length=1, max_length=16)
    name: str = Field(default="", max_length=64)
    type: PinType = PinType.UNSPECIFIED


class SuggestRequest(BaseModel):
    pins: list[PinIn] = Field(min_length=1, max_length=2000)
    strategy: str
    max_pins: int = Field(default=32, ge=2, le=500)


class SuggestResponse(BaseModel):
    strategy: str
    assignments: dict[str, int]
    unit_count: int
    changed: bool
    note: str


@router.get("/strategies")
def strategies() -> list[str]:
    return list(STRATEGIES)


@router.post("/suggest", response_model=SuggestResponse)
def suggest(req: SuggestRequest) -> SuggestResponse:
    try:
        plan = plan_units([PinInfo(p.number, p.name, p.type) for p in req.pins], req.strategy, req.max_pins)
    except PlanError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return SuggestResponse(strategy=plan.strategy, assignments=plan.assignments, unit_count=plan.unit_count, changed=plan.changed, note=plan.note)
