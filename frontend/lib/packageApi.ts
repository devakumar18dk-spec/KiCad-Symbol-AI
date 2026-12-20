import { ApiError } from "@/lib/api";
import type { FootprintRequest } from "@/lib/footprintApi";

export type Vec3 = [number, number, number];

export interface PackageStatus {
  has_symbol: boolean;
  footprint: Record<string, unknown> | null;
  footprint_name: string | null;
  model: { original_name: string; kind: string; size: number; unit: string; bbox_mm: number[] | null; generated?: boolean; notes?: string[] } | null;
  model_stale?: boolean;
  placement: { offset: Vec3; scale: Vec3; rotate: Vec3 };
  fit: { ok: boolean; ratio: number | null; rotated: boolean; messages: string[]; suggested_offset: Vec3 | null } | null;
  consistency: { ok: boolean; missing_pads: string[]; extra_pads: string[]; thermal_pad: string; messages: string[] } | null;
  warnings: string[];
  ready: boolean;
}

async function parse(response: Response): Promise<PackageStatus> {
  if (!response.ok) {
    let detail = `Request failed (${response.status})`;
    try {
      const body = await response.json();
      if (typeof body?.detail === "string") detail = body.detail;
      else if (Array.isArray(body?.detail) && body.detail[0]?.msg) detail = String(body.detail[0].msg);
    } catch { /* keep default */ }
    throw new ApiError(response.status, detail);
  }
  return response.json();
}

const json = (method: string, body: unknown): RequestInit => ({ method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

export const getPackage = (id: string) => fetch(`/api/package/${id}`).then(parse);
export const setPackageFootprint = (id: string, spec: FootprintRequest | null) => fetch(`/api/package/${id}/footprint`, json("PUT", { spec })).then(parse);
export const uploadModel = (id: string, file: File) => {
  const form = new FormData();
  form.append("file", file);
  return fetch(`/api/package/${id}/model`, { method: "POST", body: form }).then(parse);
};
export interface PackageCheck { name: string; ok: boolean | null; detail: string }
export interface PackageCandidate {
  family: string; pin_count: number; label: string; spec: FootprintRequest;
  sources: Record<string, string>; evidence: Record<string, string>; notes: string[];
  confidence?: "high" | "medium" | "low"; checks?: PackageCheck[]; dims_source?: string; footprint_name?: string;
}
export interface PackageReading { candidates: PackageCandidate[]; notes: string[]; dropped: number; provider: string | null; pin_count: number }
export async function readFootprint(id: string): Promise<PackageReading> {
  const r = await fetch(`/api/package/${id}/read-footprint`, { method: "POST" });
  if (!r.ok) {
    let detail = `Request failed (${r.status})`;
    try { const j = await r.json(); if (typeof j.detail === "string") detail = j.detail; } catch { /* keep default */ }
    throw new Error(detail);
  }
  return r.json();
}
export const deleteModel = (id: string) => fetch(`/api/package/${id}/model`, { method: "DELETE" }).then(parse);
export const setPlacement = (id: string, body: { offset?: Vec3; scale?: Vec3; rotate?: Vec3; auto_align?: boolean }) =>
  fetch(`/api/package/${id}/placement`, json("PUT", body)).then(parse);
export interface ModelPreview {
  name: string; solid_count: number; bbox: number[]; notes: string[];
  solids: { name: string; color: [number, number, number]; positions: number[] }[];
}
async function jsonOrThrow<T>(r: Response): Promise<T> {
  if (!r.ok) {
    let detail = `Request failed (${r.status})`;
    try { const j = await r.json(); if (typeof j.detail === "string") detail = j.detail; } catch { /* keep default */ }
    throw new ApiError(r.status, detail);
  }
  return r.json();
}
/** Build the 3D model from the footprint, store it as the part's STEP file and place it. */
export const generateModel = (id: string) => fetch(`/api/package/${id}/generate-model`, { method: "POST" }).then(parse);
/** The model the footprint would get, as triangles (built live, nothing stored). */
export const getModelPreview = (id: string) => fetch(`/api/package/${id}/model/preview`).then((r) => jsonOrThrow<ModelPreview>(r));
export const packageDownloadUrl = (id: string) => `/api/package/${id}/download`;

/** "1.5" -> 1.5; blank or non-numeric -> null (so a half-typed field never sends NaN). */
export function parseNum(text: string): number | null {
  if (text.trim() === "") return null;
  const n = Number(text);
  return Number.isFinite(n) ? n : null;
}

export interface AutoFootprint extends PackageReading {
  reasons: string[]; selected: number | null; applied: boolean;
  footprint_name?: string; footprint_warnings?: string[];
}
/** One click: read the datasheet, pick the package when the evidence settles it, generate and save the footprint. */
export async function autoFootprint(id: string, index?: number): Promise<AutoFootprint> {
  const r = await fetch(`/api/package/${id}/auto-footprint`, json("POST", index === undefined ? {} : { index }));
  if (!r.ok) {
    let detail = `Request failed (${r.status})`;
    try { const j = await r.json(); if (typeof j.detail === "string") detail = j.detail; } catch { /* keep default */ }
    throw new Error(detail);
  }
  return r.json();
}
