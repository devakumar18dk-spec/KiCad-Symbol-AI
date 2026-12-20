import { ApiError } from "@/lib/api";

export interface LibraryItem {
  id: string;
  part_number: string;
  component: string;
  description: string;
  manufacturer: string;
  status: string;
  tags: string[];
  pin_count: number;
  unit_count: number;
  has_symbol: boolean;
  formats: string[];
  created_at: string;
  updated_at: string;
}

export interface LibraryPage { total: number; items: LibraryItem[] }
export interface TagCount { tag: string; count: number }
export type LibrarySort = "recent" | "name" | "updated";

async function json<T>(response: Response): Promise<T> {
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

export interface LibraryQuery { q: string; tag: string | null; sort: LibrarySort; limit: number; offset: number }

export function libraryUrl(query: LibraryQuery): string {
  const params = new URLSearchParams({ sort: query.sort, limit: String(query.limit), offset: String(query.offset) });
  if (query.q.trim()) params.set("q", query.q.trim());
  if (query.tag) params.set("tag", query.tag);
  return `/api/library?${params}`;
}

export const browseLibrary = (query: LibraryQuery): Promise<LibraryPage> => fetch(libraryUrl(query)).then((r) => json<LibraryPage>(r));
export const listTags = (): Promise<TagCount[]> => fetch("/api/library/tags").then((r) => json<TagCount[]>(r));

export const saveTags = (id: string, tags: string[]): Promise<LibraryItem> =>
  fetch(`/api/library/${id}/tags`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ tags }) }).then((r) => json<LibraryItem>(r));

export async function deletePart(id: string): Promise<void> {
  const r = await fetch(`/api/projects/${id}`, { method: "DELETE" });
  if (!r.ok) throw new ApiError(r.status, `Could not delete (${r.status})`);
}

export const downloadUrl = (id: string, format: string): string => `/api/library/${id}/download?format=${encodeURIComponent(format)}`;
export const downloadAllUrl = (id: string): string => `/api/library/${id}/download-all`;

/** "a, B ,a" -> ["a","b"] (the server normalises again; this keeps the field tidy). */
export function parseTagInput(text: string): string[] {
  const out: string[] = [];
  for (const raw of text.split(",")) {
    const t = raw.trim().toLowerCase().replace(/\s+/g, " ");
    if (t && !out.includes(t)) out.push(t);
  }
  return out;
}
