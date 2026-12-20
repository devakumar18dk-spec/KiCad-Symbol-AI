// Footprint generator API helpers (stateless endpoints, see backend/app/routers/footprints.py).
import { ApiError } from "@/lib/api";

export interface FamilyInfo {
  key: string;
  label: string;
  pin_counts: string;
  default_pitch: number;
}

export interface FootprintPad {
  number: string;
  kind: "smd" | "thru_hole";
  shape: "rect" | "oval" | "roundrect";
  x: number;
  y: number;
  width: number;
  height: number;
  drill: number | null;
  layers: string[] | null;
}

export interface FootprintLine { layer: string; x1: number; y1: number; x2: number; y2: number; width: number }
export interface FootprintCircle { layer: string; cx: number; cy: number; radius: number; width: number }

export interface FootprintResult {
  name: string;
  filename: string;
  description: string;
  file_text: string;
  spec: Record<string, number | string>;
  warnings: string[];
  courtyard: [number, number, number, number];
  pads: FootprintPad[];
  lines: FootprintLine[];
  circles: FootprintCircle[];
  calc: FootprintCalc | null;
}

export interface FootprintCalc {
  standard: string;
  density: string;
  source: string;
  reference: string;
  zmax: number;
  gmin: number;
  xmax: number;
  pad_centre: number;
  pad_length: number;
  courtyard_excess: number;
  inputs: Record<string, unknown>;
}

export type Density = "least" | "nominal" | "most";

export interface ChoiceOption { value: string; label: string; pins?: number }
export type FamilyOptions = Record<string, { sizes: ChoiceOption[]; variants: ChoiceOption[] }>;

export type OverrideKey =
  | "pitch" | "body_width" | "body_length" | "lead_span" | "row_spacing"
  | "pad_length" | "pad_width" | "toe" | "drill" | "ep_width" | "ep_height"
  | "lead_len" | "lead_width" | "span_tol";

export interface FootprintRequest extends Partial<Record<OverrideKey, number>> {
  family: string;
  pin_count: number;
  part_number?: string;
  density?: Density;
  variant?: string;
  size?: string;
}

async function parse<T>(response: Response): Promise<T> {
  if (!response.ok) {
    let detail = `Request failed (${response.status})`;
    try {
      const body = await response.json();
      if (typeof body?.detail === "string") detail = body.detail;
      else if (Array.isArray(body?.detail) && body.detail[0]?.msg) detail = String(body.detail[0].msg);
    } catch {
      /* keep default */
    }
    throw new ApiError(response.status, detail);
  }
  return (await response.json()) as T;
}

export async function listFamilies(): Promise<FamilyInfo[]> {
  return parse<FamilyInfo[]>(await fetch("/api/footprints/families"));
}

export async function fetchFamilyOptions(): Promise<FamilyOptions> {
  return parse<FamilyOptions>(await fetch("/api/footprints/options"));
}

export async function suggestFamilies(pinCount: number): Promise<FamilyInfo[]> {
  return parse<FamilyInfo[]>(await fetch(`/api/footprints/suggest?pin_count=${pinCount}`));
}

export async function generateFootprint(req: FootprintRequest): Promise<FootprintResult> {
  return parse<FootprintResult>(
    await fetch("/api/footprints/generate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(req),
    })
  );
}

const IPC_LEAD: { key: OverrideKey; label: string }[] = [
  { key: "lead_len", label: "Foot length (datasheet)" }, { key: "lead_width", label: "Lead width (datasheet)" },
];
const GULL: { key: OverrideKey; label: string }[] = [
  { key: "pitch", label: "Pitch" }, { key: "body_width", label: "Body width" }, { key: "body_length", label: "Body length" },
  { key: "lead_span", label: "Lead span" }, { key: "span_tol", label: "Lead span \u00b1 tol" }, ...IPC_LEAD,
  { key: "pad_length", label: "Pad length (override)" }, { key: "pad_width", label: "Pad width (override)" },
];
const NOLEAD: { key: OverrideKey; label: string }[] = [
  { key: "pitch", label: "Pitch" }, { key: "body_width", label: "Body width" }, { key: "body_length", label: "Body length" },
  { key: "lead_len", label: "Terminal length" }, { key: "lead_width", label: "Terminal width" },
  { key: "pad_length", label: "Pad length (override)" }, { key: "pad_width", label: "Pad width (override)" },
  { key: "ep_width", label: "Exposed pad W (0 = none)" }, { key: "ep_height", label: "Exposed pad H" },
];

/** Which override fields make sense for each package family. */
export const FAMILY_FIELDS: Record<string, { key: OverrideKey; label: string }[]> = {
  dip: [{ key: "pitch", label: "Pitch" }, { key: "row_spacing", label: "Row spacing" }, { key: "drill", label: "Drill" }],
  soic: GULL, ssop: GULL, tssop: GULL, msop: GULL, qfp: GULL,
  sot23: [{ key: "pad_length", label: "Pad length" }, { key: "pad_width", label: "Pad width" }],
  qfn: NOLEAD, dfn: NOLEAD,
  chip: [{ key: "pad_length", label: "Pad length (override)" }, { key: "pad_width", label: "Pad width (override)" }],
  diode: [], power: [], header: [{ key: "drill", label: "Drill" }],
};
