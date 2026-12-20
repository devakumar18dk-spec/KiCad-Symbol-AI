"use client";

import { useEffect, useState } from "react";
import { ApiError } from "@/lib/api";
import { centerBundleUrl, centerFileUrl, fetchExportCenter, formatBytes, type CenterManifest } from "@/lib/exportApi";

const KIND_LABEL = { symbol: "Symbol", footprint: "Footprint", model3d: "3D model (STEP)", guide: "Import guide" } as const;

function DownloadIcon() {
  return (
    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
      <path d="M12 3v12m0 0l-4-4m4 4l4-4M5 21h14" />
    </svg>
  );
}

export function ExportCenter({ projectId, stale, revision }: { projectId: string; stale: boolean; revision: number }) {
  const [data, setData] = useState<CenterManifest | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    fetchExportCenter(projectId)
      .then((m) => { if (alive) { setData(m); setError(null); } })
      .catch((e) => { if (alive) setError(e instanceof ApiError ? e.message : "Could not build the export files."); });
    return () => { alive = false; };
  }, [projectId, revision, stale]);

  return (
    <section className="mt-6" aria-label="Export center" data-testid="export-center">
      <div className="label-eyebrow mb-1 flex items-center gap-2"><span className="glow-dot" />Export center</div>
      <p className="mb-4 text-[13px] text-neutral-400">
        One card per EDA tool. {data?.footprint ? <>Footprint <span className="font-mono text-neutral-300">{data.footprint}</span> is included where the tool supports it.</> : "No footprint chosen yet: pick one in the Footprint panel to include it."}
        {stale && <span className="ml-2 text-confidence-medium">Unsaved pin edits are not in these files until you save.</span>}
      </p>
      {error && <p role="alert" data-testid="export-center-error" className="mb-3 font-mono text-[12px] text-confidence-low">{error}</p>}
      <div className="grid gap-4 grid-cols-1">
        {data?.tools.map((t) => (
          <article key={t.key} className="panel flex flex-col p-5" data-testid={`export-${t.key}`}>
            <div className="flex items-center gap-2">
              <span className="h-2.5 w-2.5 rounded-full" style={{ background: t.colour, boxShadow: `0 0 8px ${t.colour}` }} />
              <h3 className="text-[15px] font-semibold text-neutral-50">{t.label}</h3>
              <span className="ml-auto rounded-sm bg-ink-700 px-1.5 py-0.5 font-mono text-[11px] text-neutral-300">{t.badge}</span>
            </div>
            <p className="mt-2 text-[12px] leading-relaxed text-neutral-400">{t.description}</p>
            {t.error ? (
              <p className="mt-4 rounded border border-confidence-low/40 bg-confidence-low/5 p-2 font-mono text-[12px] text-confidence-low">{t.error}</p>
            ) : (
              <>
                <a
                  href={centerBundleUrl(projectId, t.key)}
                  download
                  data-testid={`bundle-${t.key}`}
                  className="mt-4 flex items-center justify-between rounded-md bg-accent-500 px-3 py-2.5 text-[13px] font-semibold text-on-accent transition-colors hover:bg-accent-400"
                >
                  <span className="flex items-center gap-2"><DownloadIcon />Full {t.label.split(" ")[0]} bundle</span>
                  <span className="font-mono text-[11px] font-normal">{formatBytes(t.bundle_size)} &middot; .zip</span>
                </a>
                <div className="label-eyebrow mb-1 mt-4">Individual output files</div>
                <ul className="divide-y divide-ink-700/70 rounded border border-ink-700 bg-ink-900/60">
                  {t.files.map((f) => (
                    <li key={f.name}>
                      <a href={centerFileUrl(projectId, t.key, f.name)} download={f.name.split("/").pop()} data-testid={`file-${t.key}-${f.kind}`}
                        className="flex items-center gap-2 px-3 py-2 text-[12px] hover:bg-accent-500/5">
                        <span className="min-w-0 flex-1">
                          <span className="block truncate font-mono text-neutral-100">{f.name}</span>
                          <span className="block text-[11px] text-neutral-500">{KIND_LABEL[f.kind]}{f.note && f.kind !== "guide" && f.note !== f.kind ? ` · ${f.note}` : ""} &middot; {formatBytes(f.size)}</span>
                        </span>
                        <span className="text-accent-400"><DownloadIcon /></span>
                      </a>
                    </li>
                  ))}
                </ul>
              </>
            )}
            <p className="mt-auto pt-4 font-mono text-[11px] text-neutral-500">{t.versions}</p>
          </article>
        ))}
      </div>
    </section>
  );
}
