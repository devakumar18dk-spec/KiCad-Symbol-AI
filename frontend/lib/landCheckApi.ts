export interface LandPad {
  number: string;
  matched: boolean;
  status: "ok" | "differs" | "far" | "missing";
  ours: { x: number; y: number; w: number; h: number };
  drawn: { x: number; y: number; w: number; h: number } | null;
  dpos_mm?: number;
  dw_mm?: number;
  dh_mm?: number;
}

export interface LandCheck {
  found: boolean;
  page: number | null;
  reason?: string;
  verdict?: "agrees" | "differs";
  scale_pt_per_mm?: number;
  matched?: number;
  total?: number;
  extra_drawn?: number;
  page_width?: number;
  page_height?: number;
  pads: LandPad[];
  findings: string[];
  notes: string[];
}

/** `page` undefined = scan the datasheet for the best matching page. Throws Error(detail) on HTTP errors. */
export async function landCheck(projectId: string, page?: number): Promise<LandCheck> {
  const q = page === undefined ? "" : `?page=${page}`;
  const r = await fetch(`/api/projects/${projectId}/datasheet/land-check${q}`);
  if (!r.ok) {
    let detail = `Request failed (${r.status})`;
    try { const b = await r.json(); if (typeof b?.detail === "string") detail = b.detail; } catch { /* keep */ }
    throw new Error(detail);
  }
  return r.json();
}
