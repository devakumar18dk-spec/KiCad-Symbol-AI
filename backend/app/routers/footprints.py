"""Footprint generation API (stateless -- nothing is stored in the database).

  GET  /api/footprints/families         package families + valid pin counts
  GET  /api/footprints/suggest?pin_count=N   families that can make an N-pin part
  POST /api/footprints/generate         spec -> .kicad_mod text + geometry for a preview
"""

from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from app.services.footprint_generator import (
    CHIP_NAME, FAMILIES, FootprintError, FootprintSpec, build_footprint, chip_sizes, render_kicad_mod,
    sanitize_name, template_leads, template_sizes,
)

router = APIRouter(prefix="/api/footprints", tags=["footprints"])


class FootprintRequest(BaseModel):
    family: str
    pin_count: int = Field(ge=1, le=1000)
    part_number: str = ""
    pitch: float | None = Field(None, gt=0, le=10)
    body_width: float | None = Field(None, gt=0, le=100)
    body_length: float | None = Field(None, gt=0, le=100)
    lead_span: float | None = Field(None, gt=0, le=100)
    row_spacing: float | None = Field(None, gt=0, le=100)
    pad_length: float | None = Field(None, gt=0, le=20)
    pad_width: float | None = Field(None, gt=0, le=20)
    toe: float | None = Field(None, gt=0, le=5)
    drill: float | None = Field(None, gt=0, le=5)
    ep_width: float | None = Field(None, ge=0, le=50)
    ep_height: float | None = Field(None, ge=0, le=50)
    density: str = Field("nominal", pattern="^(least|nominal|most)$")
    variant: str | None = Field(None, max_length=16)
    lead_len: float | None = Field(None, gt=0, le=20)
    lead_width: float | None = Field(None, gt=0, le=20)
    span_tol: float | None = Field(None, ge=0, le=5)
    lead_len_tol: float | None = Field(None, ge=0, le=5)
    lead_width_tol: float | None = Field(None, ge=0, le=5)
    size: str | None = Field(None, max_length=16)
    body_height: float | None = Field(None, gt=0, le=60)
    standoff: float | None = Field(None, ge=0, le=20)


class FamilyInfo(BaseModel):
    key: str
    label: str
    pin_counts: str
    default_pitch: float


class FootprintResponse(BaseModel):
    name: str
    filename: str
    description: str
    file_text: str
    spec: dict
    warnings: list[str]
    courtyard: list[float]
    pads: list[dict]
    lines: list[dict]
    circles: list[dict]
    calc: dict | None = None


def _family_list() -> list[FamilyInfo]:
    return [FamilyInfo(key=k, label=v["label"], pin_counts=v["pin_counts"], default_pitch=v["pitch"])
            for k, v in FAMILIES.items()]


@router.get("/families", response_model=list[FamilyInfo])
def list_families() -> list[FamilyInfo]:
    return _family_list()


@router.get("/options")
def options() -> dict:
    """Per-family choices the editor needs: chip sizes / template packages / variants."""
    out: dict[str, dict] = {k: {"sizes": [], "variants": []} for k in FAMILIES}
    out["chip"]["sizes"] = [{"value": c, "label": c} for c in chip_sizes()]
    out["chip"]["variants"] = [{"value": k, "label": v} for k, v in CHIP_NAME.items()]
    for fam in ("diode", "power"):
        out[fam]["sizes"] = [{"value": k, "label": k.upper(), "pins": template_leads(k)} for k in template_sizes(fam)]
    out["qfp"]["variants"] = [{"value": v, "label": v.upper()} for v in ("lqfp", "tqfp", "pqfp", "vqfp", "mqfp")]
    out["header"]["variants"] = [{"value": "1", "label": "1 row"}, {"value": "2", "label": "2 rows"}]
    return out


@router.get("/suggest", response_model=list[FamilyInfo])
def suggest(pin_count: int = Query(..., ge=1, le=1000)) -> list[FamilyInfo]:
    """Families that can produce a footprint with exactly this many (lead) pins."""
    out = []
    for info in _family_list():
        try:
            build_footprint(FootprintSpec(info.key, pin_count))
        except FootprintError:
            continue
        out.append(info)
    return out


@router.post("/generate", response_model=FootprintResponse)
def generate(req: FootprintRequest) -> FootprintResponse:
    spec = FootprintSpec(**req.model_dump())
    try:
        fp = build_footprint(spec)
    except FootprintError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    text = render_kicad_mod(fp)
    return FootprintResponse(
        name=fp.name,
        filename=f"{sanitize_name(fp.name)}.kicad_mod",
        description=fp.description,
        file_text=text,
        spec={k: v for k, v in asdict(fp.spec).items() if v is not None},
        warnings=fp.warnings,
        courtyard=list(fp.courtyard),
        pads=[asdict(p) for p in fp.pads],
        lines=[asdict(l) for l in fp.lines],
        circles=[asdict(c) for c in fp.circles],
        calc=fp.calc,
    )
