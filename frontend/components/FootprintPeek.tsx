"use client";

import { useEffect, useRef, useState } from "react";
import { FootprintPreview } from "@/components/FootprintPanel";
import { Button } from "@/components/ui/Button";
import { generateFootprint, type FootprintRequest, type FootprintResult } from "@/lib/footprintApi";
import { Model3DView } from "@/components/Model3DView";
import { getModelPreview, getPackage, type ModelPreview } from "@/lib/packageApi";

/** The footprint that goes with this symbol, always in view. Empty until one exists, then one click makes it from the datasheet. */
export function FootprintPeek({ projectId, revision, generate, busy, model, generateModel, modelBusy }: {
  projectId: string; revision: number; generate: () => void; busy: boolean;
  model: { has: boolean; stale: boolean; generated: boolean }; generateModel: () => void; modelBusy: boolean;
}) {
  const [fp, setFp] = useState<FootprintResult | null>(null);
  const [view, setView] = useState<"2d" | "3d">("2d");
  const [preview, setPreview] = useState<ModelPreview | null>(null);
  const [previewErr, setPreviewErr] = useState<string | null>(null);
  const hadModel = useRef(model.has);

  // the moment a model is built, show it
  useEffect(() => { if (model.has && !hadModel.current) setView("3d"); hadModel.current = model.has; }, [model.has]);

  useEffect(() => {
    if (!fp) { setPreview(null); return; }
    let live = true;
    setPreviewErr(null);
    getModelPreview(projectId).then((p) => { if (live) setPreview(p); }).catch((e) => { if (live) { setPreview(null); setPreviewErr(e instanceof Error ? e.message : "No 3D preview for this package."); } });
    return () => { live = false; };
  }, [projectId, revision, fp]);

  useEffect(() => {
    let live = true;
    getPackage(projectId)
      .then((st) => (st.footprint ? generateFootprint(st.footprint as unknown as FootprintRequest) : null))
      .then((r) => { if (live) setFp(r); })
      .catch(() => { if (live) setFp(null); });
    return () => { live = false; };
  }, [projectId, revision]);

  if (fp) {
    const tab = (k: "2d" | "3d", label: string) => (
      <button type="button" role="tab" aria-selected={view === k} data-testid={`peek-${k}`} onClick={() => setView(k)}
        className={`rounded-full px-3 py-0.5 text-[12px] font-semibold ${view === k ? "bg-accent-500 text-on-accent" : "text-neutral-400 hover:text-neutral-100"}`}>{label}</button>
    );
    return (
      <div className="flex h-full min-h-0 flex-col" data-testid="footprint-peek">
        <div className="mb-2 flex shrink-0 items-center justify-between gap-2">
          <div role="tablist" aria-label="Footprint view" className="inline-flex rounded-full border border-ink-600 bg-ink-950 p-0.5">{tab("2d", "Pads")}{tab("3d", "3D")}</div>
          {view === "3d" && (
            <Button size="sm" variant={model.has && !model.stale ? "secondary" : "primary"} disabled={modelBusy || !!previewErr} onClick={generateModel} data-testid="generate-model">
              {modelBusy ? "Building…" : model.stale ? "Rebuild 3D model" : model.has ? "Rebuild" : "Generate 3D model"}
            </Button>
          )}
        </div>
        {view === "2d" ? (
          <FootprintPreview fp={fp} className="h-full min-h-0 flex-1" />
        ) : preview ? (
          <Model3DView preview={preview} className="min-h-0 flex-1" />
        ) : (
          <div className="flex min-h-0 flex-1 items-center justify-center rounded-xl border border-ink-700 p-4 text-center text-[13px] text-neutral-400" data-testid="model3d-unavailable">
            {previewErr ?? "Building the preview…"}
          </div>
        )}
        <div className="mt-2 flex shrink-0 items-center justify-between gap-2 font-mono text-[12px] text-neutral-300">
          <span className="truncate" title={fp.name}>{fp.name}</span>
          <span className="shrink-0 text-neutral-500">
            {view === "2d" ? `${fp.pads.length} pads` : model.has ? (model.stale ? "model out of date" : "model saved") : "preview only"}
          </span>
        </div>
        {view === "3d" && preview?.notes[0] && <p className="mt-1 shrink-0 text-[11px] leading-snug text-neutral-500" title={preview.notes.join("\n")}>{preview.notes[0]}</p>}
      </div>
    );
  }
  return (
    <div className="flex h-full flex-col items-center justify-center gap-3 px-6 text-center" data-testid="footprint-peek-empty">
      <svg width="64" height="40" viewBox="0 0 64 40" fill="none" aria-hidden>
        {[0, 1, 2, 3].map((i) => (<g key={i}><rect x={6 + i * 14} y="2" width="8" height="9" rx="1.5" fill="rgb(var(--gold-400))" opacity="0.8" /><rect x={6 + i * 14} y="29" width="8" height="9" rx="1.5" fill="rgb(var(--gold-400))" opacity="0.8" /></g>))}
        <rect x="4" y="15" width="56" height="10" rx="2" stroke="rgb(var(--n-500))" strokeDasharray="3 3" />
      </svg>
      <p className="max-w-[28ch] text-[13px] text-neutral-400">No footprint yet. Read the package from the datasheet and build the land pattern in one step.</p>
      <Button size="sm" disabled={busy} onClick={generate}>{busy ? "Reading the datasheet…" : "Generate footprint"}</Button>
    </div>
  );
}
