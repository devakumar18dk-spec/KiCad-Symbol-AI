import { ApiError } from "@/lib/api";

export interface LearningSummary {
  projects_reviewed: number;
  pins_checked: number;
  pins_correct: number;
  accuracy: number | null;
  name_accuracy: number | null;
  type_accuracy: number | null;
  missed_pins: number;
  extra_pins: number;
  corrections: Record<string, number>;
  by_provider: { provider: string; projects: number; pins: number; kept: number; accuracy: number | null }[];
  with_hints: { projects: number; accuracy: number | null };
  without_hints: { projects: number; accuracy: number | null };
  lessons: string[];
  hints_enabled: boolean;
}

export async function getLearningSummary(): Promise<LearningSummary> {
  const r = await fetch("/api/learning/summary");
  if (!r.ok) throw new ApiError(r.status, `Could not load learning data (${r.status})`);
  return r.json();
}

export async function forgetLearning(): Promise<number> {
  const r = await fetch("/api/learning", { method: "DELETE" });
  if (!r.ok) throw new ApiError(r.status, `Could not delete (${r.status})`);
  return (await r.json()).deleted_corrections;
}

export const exportUrl = (format: "jsonl" | "csv") => `/api/learning/export?format=${format}`;

/** 0.9234 -> "92.3%"; null (nothing measured yet) -> "n/a". */
export function pct(value: number | null): string {
  return value === null ? "n/a" : `${(value * 100).toFixed(1)}%`;
}
