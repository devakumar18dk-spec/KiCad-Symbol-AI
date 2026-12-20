export type PinType =
  | "input" | "output" | "bidirectional" | "tri_state" | "passive"
  | "power_input" | "power_output" | "open_collector" | "open_emitter"
  | "not_connected" | "unspecified";

export const PIN_TYPES: PinType[] = [
  "input", "output", "bidirectional", "tri_state", "passive",
  "power_input", "power_output", "open_collector", "open_emitter",
  "not_connected", "unspecified",
];

export type PinSide = "left" | "right" | "top" | "bottom";
export const PIN_SIDES: PinSide[] = ["left", "right", "top", "bottom"];

export type PinSource = "ocr" | "vision" | "merged" | "manual";

export interface Pin {
  number: string;
  name: string;
  type: PinType;
  side: PinSide;
  order: number;
  x: number;
  y: number;
  length: number;
  source: PinSource;
  confidence: number;
  /** 1-based unit (gate/part) this pin is drawn in. Missing = 1. */
  unit?: number;
}

/** Body rectangle of one unit (computed by layoutSymbol). */
export interface UnitBody {
  unit: number;
  width: number;
  height: number;
}

export type LayoutMode = "number" | "function";

export interface SymbolModel {
  component: string;
  reference: string;
  description: string;
  footprint: string;
  datasheet_url: string;
  manufacturer: string;
  pins: Pin[];
  body_width: number;
  body_height: number;
  /** "number" = by pin number (default); "function" = grouped by function. Missing = "number". */
  layout_mode?: LayoutMode;
  /** One body per unit, computed by layoutSymbol; body_width/body_height mirror unit 1. */
  units?: UnitBody[];
}

export type ProjectStatus = "uploaded" | "extracting" | "extracted" | "edited" | "exported" | "extraction_failed";

export interface Project {
  id: string;
  part_number: string;
  reference: string;
  status: ProjectStatus;
  has_datasheet: boolean;
  image_count: number;
  warnings: string[];
  provider_usage: Record<string, string>;
  extraction_stats: Record<string, number>;
  created_at: string;
  updated_at: string;
}

export interface UploadResponse {
  project: Project;
  message: string;
}

export interface ExtractionResponse {
  symbol: SymbolModel;
  warnings: string[];
  stats: Record<string, number>;
  provider_usage: Record<string, string>;
}

export interface ExportResponse {
  filename: string;
  download_url: string;
  pin_count: number;
  kicad_sym_text: string;
}

export interface ProviderStatus {
  name: string;
  display_name: string;
  configured: boolean;
}

export interface ApiErrorBody {
  detail: string;
}

export function emptyPin(order = 0): Pin {
  return {
    number: "", name: "", type: "unspecified", side: "left", order,
    x: 0, y: 0, length: 2.54, source: "manual", confidence: 1,
  };
}
