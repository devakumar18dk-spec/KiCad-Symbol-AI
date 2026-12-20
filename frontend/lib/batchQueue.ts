// Batch queue runner. Pure logic (no React, no fetch) so it can be unit-tested in Node.
// Parts are processed ONE AT A TIME (free AI tiers rate-limit hard). A failure on one
// part never stops the rest. Rate-limit/overload errors are retried with back-off.

export type RowStatus = "waiting" | "uploading" | "extracting" | "done" | "failed" | "cancelled";

export interface BatchRow {
  id: string; // local row id
  partNumber: string;
  datasheet: File | null;
  images: File[];
  status: RowStatus;
  projectId?: string;
  pins?: number;
  warnings?: number;
  error?: string;
  attempts?: number;
}

export interface QueueDeps {
  createProject(row: BatchRow): Promise<string>; // returns project id
  extract(projectId: string): Promise<{ pins: number; warnings: number }>;
  sleep(ms: number): Promise<void>;
}

export const RETRYABLE = /429|503|quota|rate.?limit|overload|unavailable|try again/i;
// Must match backend settings.min/max_images_per_project and UploadForm.
export const MIN_IMAGES = 2;
export const MAX_IMAGES = 3;
export const MAX_RETRIES = 2;
export const BACKOFF_MS = [5000, 20000];

/** Why a row can't be queued (null = ready). */
export function rowProblem(r: Pick<BatchRow, "partNumber" | "datasheet" | "images">): string | null {
  if (!r.partNumber.trim()) return "part number missing";
  if (!r.datasheet) return "datasheet PDF missing";
  if (r.images.length < MIN_IMAGES) return `needs ${MIN_IMAGES}-${MAX_IMAGES} pinout images (has ${r.images.length})`;
  if (r.images.length > MAX_IMAGES) return `needs ${MIN_IMAGES}-${MAX_IMAGES} pinout images (has ${r.images.length})`;
  return null;
}

export async function runQueue(
  rows: BatchRow[],
  deps: QueueDeps,
  onUpdate: (row: BatchRow) => void,
  isCancelled: () => boolean = () => false,
): Promise<BatchRow[]> {
  const out = rows.map((r) => ({ ...r }));
  const set = (r: BatchRow, patch: Partial<BatchRow>) => {
    Object.assign(r, patch);
    onUpdate({ ...r });
  };
  for (const row of out) {
    if (row.status === "done") continue; // allow "retry failed only"
    if (isCancelled()) { set(row, { status: "cancelled" }); continue; }
    const problem = rowProblem(row);
    if (problem) { set(row, { status: "failed", error: problem }); continue; }
    let attempt = 0;
    for (;;) {
      try {
        if (!row.projectId) {
          set(row, { status: "uploading", error: undefined });
          set(row, { projectId: await deps.createProject(row) });
        }
        set(row, { status: "extracting", error: undefined });
        const res = await deps.extract(row.projectId!);
        set(row, { status: "done", pins: res.pins, warnings: res.warnings, error: undefined, attempts: attempt + 1 });
        break;
      } catch (e) {
        const msg = e instanceof Error ? e.message : String(e);
        if (attempt < MAX_RETRIES && RETRYABLE.test(msg) && !isCancelled()) {
          set(row, { error: `retrying (${attempt + 1}/${MAX_RETRIES}): ${msg}` });
          await deps.sleep(BACKOFF_MS[Math.min(attempt, BACKOFF_MS.length - 1)]);
          attempt++;
          continue;
        }
        set(row, { status: "failed", error: msg, attempts: attempt + 1 });
        break;
      }
    }
  }
  return out;
}
