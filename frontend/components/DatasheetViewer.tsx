"use client";

import { useEffect, useRef, useState } from "react";
import { cn } from "@/lib/utils";
import { landCheck, type LandCheck } from "@/lib/landCheckApi";

const PAD_COLOR: Record<string, string> = { ok: "#16a34a", differs: "#d97706", far: "#dc2626", missing: "#dc2626" };

interface Info { pages: number; pins: number | null; package: number | null }

/** The real datasheet page next to the pins, so verifying means checking against the source. The selected pin's name is highlighted on the page. */
export function DatasheetViewer({ projectId, pinName }: { projectId: string; pinName?: string }) {
  const [info, setInfo] = useState<Info | null>(null);
  const [page, setPage] = useState(0);
  const [failed, setFailed] = useState(false);
  const [loading, setLoading] = useState(true);
  const [ov, setOv] = useState<LandCheck | null>(null);
  const [ovBusy, setOvBusy] = useState(false);
  const [ovError, setOvError] = useState("");
  const [showOv, setShowOv] = useState(true);
  const pane = useRef<HTMLDivElement>(null);

  async function runOverlay(scan: boolean) {
    setOvBusy(true); setOvError(""); setOv(null);
    try {
      const r = await landCheck(projectId, scan ? undefined : page);
      setOv(r);
      if (scan && r.found && r.page !== null) setPage(r.page);
    } catch (e) { setOvError(e instanceof Error ? e.message : "Check failed"); }
    finally { setOvBusy(false); }
  }
  useEffect(() => { setOv(null); setOvError(""); }, [page, projectId]);
  useEffect(() => {   // bring the matched pattern into view: the page is taller than the pane
    const el = pane.current;
    if (!el || !ov?.found || !ov.page_height || !ov.pads.length) return;
    const mid = ov.pads.reduce((a, p) => a + p.ours.y, 0) / ov.pads.length;
    el.scrollTop = Math.max(0, (mid / ov.page_height) * el.scrollHeight - el.clientHeight / 2);
  }, [ov]);

  useEffect(() => {
    let live = true;
    setInfo(null); setFailed(false);
    fetch(`/api/projects/${projectId}/datasheet/info`)
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(String(r.status)))))
      .then((j: Info) => { if (live) { setInfo(j); setPage(j.pins ?? 0); } })
      .catch(() => { if (live) setFailed(true); });
    return () => { live = false; };
  }, [projectId]);

  const src = info ? `/api/projects/${projectId}/datasheet/page/${page}.png?width=1000${pinName ? `&highlight=${encodeURIComponent(pinName)}` : ""}` : "";
  useEffect(() => { if (src) setLoading(true); }, [src]);

  const chip = (label: string, target: number | null) => (
    <button
      type="button" disabled={target === null} onClick={() => target !== null && setPage(target)}
      className={cn("rounded-full border px-2.5 py-0.5 text-[12px] transition-colors disabled:cursor-not-allowed disabled:opacity-40",
        target !== null && page === target ? "border-accent-500 bg-accent-500/10 text-accent-400" : "border-ink-700 text-neutral-400 hover:text-accent-400")}
    >
      {label}
    </button>
  );

  return (
    <div className="flex h-full min-h-0 flex-col" data-testid="datasheet-viewer">
      <div className="mb-2 flex shrink-0 flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-1.5">
          {chip("Pin table", info?.pins ?? null)}
          {chip("Package drawing", info?.package ?? null)}
        </div>
        {info && (
          <div className="flex items-center gap-1 font-mono text-[12px] text-neutral-400">
            <button type="button" aria-label="Previous page" disabled={page <= 0} onClick={() => setPage((p) => p - 1)} className="rounded px-1.5 py-0.5 hover:text-accent-400 disabled:opacity-30">&#8249;</button>
            <span data-testid="datasheet-page">page {page + 1} / {info.pages}</span>
            <button type="button" aria-label="Next page" disabled={page >= info.pages - 1} onClick={() => setPage((p) => p + 1)} className="rounded px-1.5 py-0.5 hover:text-accent-400 disabled:opacity-30">&#8250;</button>
          </div>
        )}
      </div>
      <div ref={pane} className="relative min-h-0 flex-1 overflow-auto rounded-md border border-ink-700 bg-white">
        {failed && <p className="p-4 text-[13px] text-neutral-500">No datasheet page to show for this part.</p>}
        {!failed && !info && <p className="p-4 text-[13px] text-neutral-500">Opening the datasheet…</p>}
        {src && (
          // eslint-disable-next-line @next/next/no-img-element
          <div className="relative">
            <img key={src} src={src} alt={`Datasheet page ${page + 1}`} onLoad={() => setLoading(false)} onError={() => setFailed(true)} className={cn("block w-full transition-opacity", loading ? "opacity-40" : "opacity-100")} />
            {ov?.found && showOv && ov.page === page && (
              <svg data-testid="land-overlay" className="pointer-events-none absolute inset-0 h-full w-full" viewBox={`0 0 ${ov.page_width} ${ov.page_height}`} preserveAspectRatio="none">
                {ov.pads.map((p) => (
                  <g key={p.number + p.ours.x + p.ours.y} data-pad={p.number} data-status={p.status}>
                    <rect x={p.ours.x - p.ours.w / 2} y={p.ours.y - p.ours.h / 2} width={p.ours.w} height={p.ours.h} fill={PAD_COLOR[p.status]} fillOpacity={0.35} stroke={PAD_COLOR[p.status]} strokeWidth={0.6} />
                    <text x={p.ours.x} y={p.ours.y} fontSize={Math.max(3, Math.min(p.ours.w, p.ours.h) * 0.7)} textAnchor="middle" dominantBaseline="central" fill="#111" fontFamily="monospace">{p.number}</text>
                  </g>
                ))}
              </svg>
            )}
          </div>
        )}
      </div>
      <div className="mt-1.5 shrink-0 space-y-1 text-[12px]" data-testid="land-check">
        <div className="flex flex-wrap items-center gap-1.5">
          <button type="button" disabled={ovBusy || !info} onClick={() => void runOverlay(false)} className="rounded-full border border-ink-700 px-2.5 py-0.5 text-neutral-300 hover:text-accent-400 disabled:opacity-40" data-testid="land-run">{ovBusy ? "Checking…" : "Overlay footprint on this page"}</button>
          <button type="button" disabled={ovBusy || !info} onClick={() => void runOverlay(true)} className="rounded-full border border-ink-700 px-2.5 py-0.5 text-neutral-400 hover:text-accent-400 disabled:opacity-40" data-testid="land-scan">Find the land pattern</button>
          {ov?.found && <label className="flex items-center gap-1 text-neutral-400"><input type="checkbox" checked={showOv} onChange={(e) => setShowOv(e.target.checked)} /> show overlay</label>}
        </div>
        {ovError && <p className="text-red-400" data-testid="land-error">{ovError}</p>}
        {ov && !ov.found && <p className="text-neutral-400" data-testid="land-none">{ov.reason ?? "No land pattern found."}</p>}
        {ov?.found && (
          <div data-testid="land-result" className="rounded-md border border-ink-700 p-2 text-neutral-300">
            <p className={ov.verdict === "agrees" ? "text-emerald-400" : "text-amber-400"}>{ov.verdict === "agrees" ? "Agrees with the drawing" : "Differs from the drawing"} ({ov.matched}/{ov.total} pads found on page {(ov.page ?? 0) + 1})</p>
            {ov.findings.map((f) => <p key={f}>{f}</p>)}
            <ul className="mt-1 list-disc pl-4 text-[11px] text-neutral-500">{ov.notes.map((n) => <li key={n}>{n}</li>)}</ul>
          </div>
        )}
      </div>
      {pinName && <p className="mt-1.5 shrink-0 text-[11px] text-neutral-500">Highlighting <span className="font-mono text-neutral-300">{pinName}</span> where the page text contains it.</p>}
    </div>
  );
}
