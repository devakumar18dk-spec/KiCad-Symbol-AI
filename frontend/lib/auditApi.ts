import { ApiError } from "@/lib/api";

export type Severity = "error" | "warning" | "info";
export interface LintFinding { id: string; severity: Severity; message: string; klc: string; where: string }
export interface LintSummary { error: number; warning: number; info: number; ok: boolean }
export interface LintItem { name: string; findings: LintFinding[]; summary: LintSummary }
export interface LintFileReport { name: string; kind: "footprint" | "symbol" | "skipped"; items: LintItem[]; error: string | null }
export interface AuditTotals { files: number; items: number; error: number; warning: number; info: number; unreadable: number; clean_items: number }
export interface AuditResult { reports: LintFileReport[]; totals: AuditTotals; covered_rules: { footprint: string[]; symbol: string[] }; note?: string }

async function parse(response: Response): Promise<AuditResult> {
  if (!response.ok) {
    let detail = `Request failed (${response.status})`;
    try {
      const body = await response.json();
      if (typeof body?.detail === "string") detail = body.detail;
    } catch { /* keep default */ }
    throw new ApiError(response.status, detail);
  }
  return response.json();
}

export async function auditFiles(files: File[]): Promise<AuditResult> {
  const form = new FormData();
  for (const f of files) form.append("files", f, f.name);
  return parse(await fetch("/api/audit/files", { method: "POST", body: form }));
}

export async function lintProject(projectId: string): Promise<AuditResult> {
  return parse(await fetch(`/api/projects/${projectId}/lint`));
}
