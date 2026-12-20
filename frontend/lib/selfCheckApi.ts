import { ApiError } from "@/lib/api";
import type { SymbolModel } from "@/lib/types";

export interface SelfCheckFinding {
  kind: string;
  severity: "error" | "warn" | "info";
  pin: string | null;
  message: string;
  source: "rules" | "ai";
}

export interface SelfCheckResult {
  findings: SelfCheckFinding[];
  notes: string[];
  ai_ran: boolean;
  ai_provider: string | null;
  ai_dropped: number;
  datasheet_rows: number;
}

/** Re-runs the self-check on the pins as currently shown in the editor (unsaved edits included).
 *  It is a pure report: nothing is saved or changed on the server. */
export async function runSelfCheck(projectId: string, symbol: SymbolModel): Promise<SelfCheckResult> {
  const response = await fetch(`/api/projects/${projectId}/self-check`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ symbol }),
  });
  if (!response.ok) {
    let detail = `Request failed (${response.status})`;
    try { const b = await response.json(); if (typeof b?.detail === "string") detail = b.detail; } catch {}
    throw new ApiError(response.status, detail);
  }
  return response.json() as Promise<SelfCheckResult>;
}
