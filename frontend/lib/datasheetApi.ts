import { ApiError } from "@/lib/api";

export interface DatasheetResult {
  found: boolean;
  part_number: string;
  token: string;
  url: string;
  source: string;
  pages: number;
  matched: string;
  size: number;
  note: string;
  tried: string[];
}

export async function fetchDatasheet(partNumber: string): Promise<{ result: DatasheetResult; file: File | null }> {
  const response = await fetch("/api/datasheet/fetch", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ part_number: partNumber }),
  });
  if (!response.ok) {
    let detail = `Request failed (${response.status})`;
    try {
      const body = await response.json();
      if (typeof body?.detail === "string") detail = body.detail;
    } catch { /* keep default */ }
    throw new ApiError(response.status, detail);
  }
  const result: DatasheetResult = await response.json();
  if (!result.found) return { result, file: null };
  const pdf = await fetch(`/api/datasheet/fetched/${result.token}`);
  if (!pdf.ok) throw new ApiError(pdf.status, "The datasheet was found but could not be downloaded. Try again.");
  const blob = await pdf.blob();
  const safe = partNumber.replace(/[^A-Za-z0-9._-]/g, "_").slice(0, 40) || "datasheet";
  return { result, file: new File([blob], `${safe}-datasheet.pdf`, { type: "application/pdf" }) };
}

export function describeSource(result: DatasheetResult): string {
  let host = result.source;
  try { host = new URL(result.url).hostname; } catch { /* keep source */ }
  return `Found on ${host} (${result.pages} page${result.pages === 1 ? "" : "s"}, mentions ${result.matched}). Check it is the right part before you continue.`;
}
