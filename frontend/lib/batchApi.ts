import { ApiError, createProject, extractPins } from "@/lib/api";
import type { BatchRow, QueueDeps } from "@/lib/batchQueue";

export const realDeps: QueueDeps = {
  async createProject(row: BatchRow) {
    const res = await createProject({ partNumber: row.partNumber.trim(), reference: "U", datasheet: row.datasheet!, images: row.images });
    return res.project.id;
  },
  async extract(projectId: string) {
    const res = await extractPins(projectId);
    return { pins: res.symbol.pins.length, warnings: res.warnings.length };
  },
  sleep: (ms) => new Promise((r) => setTimeout(r, ms)),
};

export const FOOTPRINT_CHOICES = [
  { key: "", label: "No footprints" },
  { key: "dip", label: "DIP" },
  { key: "soic", label: "SOIC" },
  { key: "tssop", label: "TSSOP" },
  { key: "sot23", label: "SOT-23" },
  { key: "qfp", label: "QFP" },
  { key: "qfn", label: "QFN" },
];

/** Asks the backend to assemble the zip; returns the blob + the server's ok/skipped/failed counts. */
export async function buildLibrary(projectIds: string[], formats: string[], footprintFamily: string): Promise<{ blob: Blob; counts: string }> {
  const response = await fetch("/api/batch/library", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ project_ids: projectIds, formats, footprint_family: footprintFamily || null }),
  });
  if (!response.ok) {
    let detail = `Request failed (${response.status})`;
    try { const b = await response.json(); if (typeof b?.detail === "string") detail = b.detail; } catch {}
    throw new ApiError(response.status, detail);
  }
  return { blob: await response.blob(), counts: response.headers.get("X-Library-Counts") ?? "" };
}
