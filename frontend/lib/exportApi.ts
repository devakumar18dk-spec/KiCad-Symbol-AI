// Multi-format export helpers. Kept in its own file so it doesn't touch
// lib/api.ts. To add a format later, add one entry to EXPORT_FORMATS (and the
// matching exporter on the backend, app/services/export_formats.py).

import { ApiError } from "@/lib/api";

export type ExportFormatKey = "kicad" | "eagle" | "easyeda";

export interface ExportFormatOption {
  key: ExportFormatKey;
  label: string; // short name on the toggle
  buttonLabel: string; // text on the export button
  extension: string;
  hint: string;
}

export const EXPORT_FORMATS: ExportFormatOption[] = [
  { key: "kicad", label: "KiCad", buttonLabel: "Export .kicad_sym", extension: ".kicad_sym", hint: "Open in KiCad's Symbol Editor (File → Add Library)" },
  { key: "eagle", label: "EAGLE", buttonLabel: "Export .lbr", extension: ".lbr", hint: "EAGLE / Fusion Electronics library. Includes a placeholder footprint — replace it before building a PCB" },
  { key: "easyeda", label: "EasyEDA", buttonLabel: "Export EasyEDA .json", extension: ".easyeda.json", hint: "EasyEDA schematic-symbol .json (pins + body only, no footprint). EasyEDA can import EasyEDA-format .json files \u2014 check the imported symbol carefully" },
];

export interface ExportResult {
  filename: string;
  download_url: string;
  pin_count: number;
  format: ExportFormatKey;
  file_text: string;
}

export async function exportSymbolAs(projectId: string, format: ExportFormatKey): Promise<ExportResult> {
  const response = await fetch(`/api/projects/${projectId}/export?format=${format}`, { method: "POST" });
  if (!response.ok) {
    let detail = `Request failed (${response.status})`;
    try {
      const body = await response.json();
      if (typeof body?.detail === "string") detail = body.detail;
    } catch {
      /* keep default message */
    }
    throw new ApiError(response.status, detail);
  }
  return (await response.json()) as ExportResult;
}

export function downloadUrlFor(projectId: string, format: ExportFormatKey): string {
  return `/api/projects/${projectId}/export/download?format=${format}`;
}

// ---- Export center (per-EDA bundles)

export interface CenterFile { name: string; kind: "symbol" | "footprint" | "model3d" | "guide"; size: number; note: string }
export interface CenterTool {
  key: ExportFormatKey;
  label: string;
  badge: string;
  colour: string;
  description: string;
  versions: string;
  bundle_name: string;
  bundle_size: number;
  files: CenterFile[];
  error: string | null;
}
export interface CenterManifest { part_number: string; footprint: string | null; tools: CenterTool[] }

export async function fetchExportCenter(projectId: string): Promise<CenterManifest> {
  const response = await fetch(`/api/projects/${projectId}/export/center`);
  if (!response.ok) {
    let detail = `Request failed (${response.status})`;
    try {
      const body = await response.json();
      if (typeof body?.detail === "string") detail = body.detail;
    } catch { /* keep default */ }
    throw new ApiError(response.status, detail);
  }
  return (await response.json()) as CenterManifest;
}

export const centerBundleUrl = (projectId: string, key: ExportFormatKey) => `/api/projects/${projectId}/export/center/${key}/bundle`;
export const centerFileUrl = (projectId: string, key: ExportFormatKey, name: string) =>
  `/api/projects/${projectId}/export/center/${key}/file?name=${encodeURIComponent(name)}`;

export function formatBytes(n: number): string {
  if (n < 1024) return `${n} B`;
  return `${(n / 1024).toFixed(1)} KB`;
}
