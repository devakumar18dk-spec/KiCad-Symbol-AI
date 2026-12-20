"use client";

import Link from "next/link";
import { useRef, useState } from "react";
import { AppHeader } from "@/components/AppHeader";
import { EXPORT_FORMATS, type ExportFormatKey } from "@/lib/exportApi";
import { FOOTPRINT_CHOICES, buildLibrary, realDeps } from "@/lib/batchApi";
import { rowProblem, runQueue, type BatchRow, type RowStatus } from "@/lib/batchQueue";

let counter = 0;
const newRow = (): BatchRow => ({ id: `r${++counter}`, partNumber: "", datasheet: null, images: [], status: "waiting" });

const BADGE: Record<RowStatus, string> = {
  waiting: "text-neutral-400 border-ink-600",
  uploading: "text-amber-300 border-amber-500/50",
  extracting: "text-amber-300 border-amber-500/50",
  done: "text-ok-300 border-ok-500/50",
  failed: "text-red-300 border-red-500/50",
  cancelled: "text-neutral-500 border-ink-600",
};

export default function BatchPage() {
  const [rows, setRows] = useState<BatchRow[]>([newRow(), newRow()]);
  const [formats, setFormats] = useState<ExportFormatKey[]>(["kicad"]);
  const [family, setFamily] = useState("");
  const [running, setRunning] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const cancelRef = useRef(false);

  const patch = (id: string, p: Partial<BatchRow>) => setRows((rs) => rs.map((r) => (r.id === id ? { ...r, ...p } : r)));
  const doneRows = rows.filter((r) => r.status === "done" && r.projectId);
  const isBlank = (r: BatchRow) => !r.partNumber.trim() && !r.datasheet && r.images.length === 0;
  const todo = rows.filter((r) => r.status !== "done" && !isBlank(r));

  async function run() {
    cancelRef.current = false;
    setRunning(true);
    setMessage(null);
    const active = rows.filter((r) => !isBlank(r));
    setRows((rs) => (rs.some((r) => !isBlank(r)) ? rs.filter((r) => !isBlank(r)) : rs).map((r) => (r.status === "done" ? r : { ...r, status: "waiting", error: undefined })));
    await runQueue(active, realDeps, (u) => setRows((rs) => rs.map((r) => (r.id === u.id ? u : r))), () => cancelRef.current);
    setRunning(false);
  }

  async function download() {
    setMessage(null);
    try {
      const { blob, counts } = await buildLibrary(doneRows.map((r) => r.projectId!), formats, family);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "kicad-symbol-ai-library.zip";
      a.click();
      URL.revokeObjectURL(url);
      setMessage(`Library downloaded (${counts}). See REPORT.txt inside the zip.`);
    } catch (e) {
      setMessage(e instanceof Error ? e.message : String(e));
    }
  }

  const toggleFormat = (k: ExportFormatKey) =>
    setFormats((f) => (f.includes(k) ? (f.length > 1 ? f.filter((x) => x !== k) : f) : [...f, k]));

  return (
    <>
      <AppHeader />
      <main className="mx-auto max-w-4xl px-6 py-10">
        <div className="label-eyebrow mb-2">Batch mode</div>
        <h1 className="text-2xl font-semibold text-neutral-50">Many parts, one library</h1>
        <p className="mt-2 text-sm text-neutral-400">
          Add one row per part (part number, datasheet PDF, pinout image(s)). Parts run one at a time; a failed part never stops the rest.
          Open any finished part to verify its pins before downloading &mdash; the zip uses the latest saved pins.
        </p>

        <div className="mt-6 space-y-3">
          {rows.map((r, i) => {
            const problem = rowProblem(r);
            return (
              <div key={r.id} className="panel p-4" data-testid="batch-row">
                <div className="flex flex-wrap items-center gap-3">
                  <span className="font-mono text-xs text-neutral-500">{i + 1}</span>
                  <input
                    aria-label="Part number" placeholder="Part number (e.g. NE555)" value={r.partNumber} disabled={running || r.status === "done"}
                    onChange={(e) => patch(r.id, { partNumber: e.target.value })}
                    className="w-48 rounded border border-ink-600 bg-ink-800 px-2 py-1.5 text-sm text-neutral-100"
                  />
                  <label className="text-xs text-neutral-400">
                    Datasheet{" "}
                    <input aria-label="Datasheet" type="file" accept="application/pdf,.pdf" disabled={running || r.status === "done"}
                      onChange={(e) => patch(r.id, { datasheet: e.target.files?.[0] ?? null })} className="w-44 text-xs" />
                  </label>
                  <label className="text-xs text-neutral-400">
                    Pinout images{" "}
                    <input aria-label="Pinout images" type="file" accept="image/*" multiple disabled={running || r.status === "done"}
                      onChange={(e) => patch(r.id, { images: Array.from(e.target.files ?? []) })} className="w-44 text-xs" />
                  </label>
                  <span className={`ml-auto rounded border px-2 py-0.5 font-mono text-[11px] uppercase ${BADGE[r.status]}`} data-testid="row-status">
                    {r.status}
                  </span>
                  <button disabled={running || rows.length === 1} onClick={() => setRows((rs) => rs.filter((x) => x.id !== r.id))}
                    className="text-xs text-neutral-500 hover:text-red-300 disabled:opacity-30" aria-label="Remove row">remove</button>
                </div>
                <div className="mt-2 font-mono text-[11px] text-neutral-500">
                  {r.status === "done" && r.projectId && (
                    <>
                      {r.pins} pins, {r.warnings} warning(s) &middot;{" "}
                      <Link className="text-accent-400 hover:underline" href={`/editor?project=${r.projectId}`} target="_blank">verify pins</Link>
                    </>
                  )}
                  {r.error && <span className="text-red-300">{r.error}</span>}
                  {r.status === "waiting" && !r.error && problem && (r.partNumber || r.datasheet || r.images.length > 0) && <span>needs: {problem}</span>}
                </div>
              </div>
            );
          })}
        </div>

        <div className="mt-4 flex flex-wrap items-center gap-3">
          <button disabled={running || rows.length >= 50} onClick={() => setRows((rs) => [...rs, newRow()])}
            className="rounded border border-ink-600 px-3 py-1.5 text-sm text-neutral-300 hover:border-accent-500/60 disabled:opacity-40">+ Add part</button>
          {!running ? (
            <button disabled={todo.length === 0} onClick={run}
              className="rounded bg-accent-500 px-4 py-1.5 text-sm font-semibold text-on-accent hover:bg-accent-400 disabled:opacity-40">
              {doneRows.length > 0 ? `Run remaining (${todo.length})` : `Run batch (${todo.length})`}
            </button>
          ) : (
            <button onClick={() => (cancelRef.current = true)} className="rounded border border-red-500/60 px-4 py-1.5 text-sm text-red-300">Stop after current part</button>
          )}
        </div>

        <div className="panel mt-8 p-4">
          <div className="label-eyebrow mb-3">Library</div>
          <div className="flex flex-wrap items-center gap-4 text-sm text-neutral-300">
            {EXPORT_FORMATS.map((f) => (
              <label key={f.key} className="flex items-center gap-1.5">
                <input type="checkbox" checked={formats.includes(f.key)} onChange={() => toggleFormat(f.key)} /> {f.label}
              </label>
            ))}
            <label className="flex items-center gap-1.5">
              Footprints{" "}
              <select aria-label="Footprint family" value={family} onChange={(e) => setFamily(e.target.value)}
                className="rounded border border-ink-600 bg-ink-800 px-2 py-1 text-sm">
                {FOOTPRINT_CHOICES.map((c) => <option key={c.key} value={c.key}>{c.label}</option>)}
              </select>
            </label>
          </div>
          <button disabled={running || doneRows.length === 0} onClick={download}
            className="mt-4 rounded bg-accent-500 px-4 py-1.5 text-sm font-semibold text-on-accent hover:bg-accent-400 disabled:opacity-40">
            Download library zip ({doneRows.length} part{doneRows.length === 1 ? "" : "s"})
          </button>
          {message && <p className="mt-3 font-mono text-xs text-neutral-400" role="status">{message}</p>}
        </div>
      </main>
    </>
  );
}
