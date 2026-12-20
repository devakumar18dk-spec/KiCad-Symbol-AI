import { ApiError } from "@/lib/api";

export interface CalcOption { value: string; label: string }
export interface CalcInput {
  key: string;
  label: string;
  unit: string;
  default: number | string;
  hint: string;
  options: CalcOption[];
  min: number | null;
  max: number | null;
}
export interface CalcDef {
  id: string;
  title: string;
  category: string;
  standard: string;
  summary: string;
  formula: string;
  inputs: CalcInput[];
}
export interface CalcCatalog { categories: Record<string, string>; calculators: CalcDef[] }
export interface CalcOutput {
  label: string;
  value: number | string;
  unit: string;
  status: "pass" | "warn" | "fail" | null;
  note: string;
}

async function parse<T>(response: Response): Promise<T> {
  if (!response.ok) {
    let detail = `Request failed (${response.status})`;
    try {
      const body = await response.json();
      if (typeof body?.detail === "string") detail = body.detail;
    } catch { /* keep default */ }
    throw new ApiError(response.status, detail);
  }
  return (await response.json()) as T;
}

export async function fetchCalculators(): Promise<CalcCatalog> {
  return parse<CalcCatalog>(await fetch("/api/calculators"));
}

export async function runCalculator(id: string, values: Record<string, number | string>): Promise<CalcOutput[]> {
  return parse<CalcOutput[]>(
    await fetch(`/api/calculators/${id}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ values }),
    })
  );
}
