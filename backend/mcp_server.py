"""MCP server exposing the verified part generator to any MCP client (any MCP-capable assistant).

    python3 mcp_server.py            # stdio transport

Tools (all pure functions, no network, no files written):
  list_footprint_families()                      families and pin-count rules
  generate_footprint(family, pin_count, ...)     .kicad_mod text + warnings + the IPC-7351 inputs used
  build_step_model(family, pin_count, ...)       STEP text generated from the same footprint + notes on typical values
  lint_kicad_file(kind, text, filename?)         KLC-style findings for a .kicad_mod / .kicad_sym text

Same code as the web app (app.services.*), so results match what the UI exports. It does not place anything in KiCad:
combine it with a KiCad MCP server (schematic/PCB editing) for that."""
from __future__ import annotations

from dataclasses import asdict

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from app.services import klc_lint, model_builder
from app.services.footprint_generator import FAMILIES, FootprintError, FootprintSpec, build_footprint, render_kicad_mod

server = MCPServer("kicad-symbol-ai")

_SPEC_FIELDS = ("pitch", "body_width", "body_length", "lead_span", "row_spacing", "pad_length", "pad_width", "toe", "drill",
                "ep_width", "ep_height", "density", "variant", "lead_len", "lead_width", "size", "body_height", "standoff")


def _spec(family: str, pin_count: int, options: dict | None) -> FootprintSpec:
    options = dict(options or {})
    unknown = sorted(set(options) - set(_SPEC_FIELDS))
    if unknown:
        raise ToolError(f"Unknown option(s) {unknown}. Allowed: {', '.join(_SPEC_FIELDS)}")
    return FootprintSpec(family=family, pin_count=pin_count, **options)


@server.tool()
def list_footprint_families() -> list[dict]:
    """The package families the generator can build, with label, allowed pin counts and default pitch."""
    return [{"family": k, **{f: v for f, v in d.items() if f in ("label", "pin_counts", "pitch")}} for k, d in FAMILIES.items()]


@server.tool()
def generate_footprint(family: str, pin_count: int, options: dict | None = None) -> dict:
    """Generate a KiCad footprint (.kicad_mod text). `options` may set datasheet values such as pitch, body_width, body_length,
    lead_span, lead_len, lead_width, ep_width, ep_height, density (least|nominal|most), variant, size. Values not given come
    from the family catalog or an estimate: read `warnings` and compare with the datasheet before using the result."""
    try:
        fp = build_footprint(_spec(family, pin_count, options))
    except (FootprintError, ValueError) as exc:
        raise ToolError(str(exc)) from exc
    return {"name": fp.name, "pads": len(fp.pads), "warnings": fp.warnings, "calc": fp.calc, "kicad_mod": render_kicad_mod(fp)}


@server.tool()
def build_step_model(family: str, pin_count: int, options: dict | None = None) -> dict:
    """Build a 3D model (STEP, mm) from the footprint for the same arguments. Package height, lead thickness and standoff are
    family-typical unless body_height / standoff are given; `notes` lists every typical value used."""
    try:
        fp = build_footprint(_spec(family, pin_count, options))
        model = model_builder.build_model(fp)
    except (FootprintError, model_builder.ModelBuildError, ValueError) as exc:
        raise ToolError(str(exc)) from exc
    bbox = [round(v, 3) for v in model.bbox()]
    return {"footprint": fp.name, "solids": len(model.solids), "bbox_mm": bbox, "notes": model.notes, "warnings": model.warnings,
            "step": model_builder.to_step(model, fp.name).decode("ascii")}


@server.tool()
def lint_kicad_file(kind: str, text: str, filename: str | None = None) -> dict:
    """Check a KiCad 6+ file against a subset of the KiCad Library Convention. kind is 'footprint' or 'symbol'.
    A clean result is not a KLC compliance claim: see `covered_rules`."""
    try:
        if kind == "footprint":
            items = {(filename or "footprint"): klc_lint.lint_footprint(text, filename)}
        elif kind == "symbol":
            items = klc_lint.lint_symbol_lib(text)
        else:
            raise ToolError("kind must be 'footprint' or 'symbol'")
    except klc_lint.LintInputError as exc:
        raise ToolError(str(exc)) from exc
    return {"items": {n: {"summary": klc_lint.summarize(f), "findings": [asdict(x) for x in f]} for n, f in items.items()},
            "covered_rules": klc_lint.COVERED[kind]}


if __name__ == "__main__":
    server.run()
