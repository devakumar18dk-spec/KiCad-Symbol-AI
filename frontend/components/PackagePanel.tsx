"use client";

import { useCallback, useEffect, useState } from "react";
import { ApiError } from "@/lib/api";
import {
  deleteModel, generateModel, getPackage, packageDownloadUrl, parseNum, readFootprint, setPackageFootprint, setPlacement, uploadModel,
  type PackageReading, type PackageStatus, type Vec3,
} from "@/lib/packageApi";
import { Card } from "@/components/ui/Card";
import { Button } from "@/components/ui/Button";
import { Input } from "@/components/ui/Input";

interface Props {
  projectId: string;
  /** Bump to reload after the footprint was saved elsewhere. */
  revision: number;
}

const AXES = ["X", "Y", "Z"] as const;

export function PackagePanel({ projectId, revision }: Props) {
  const [status, setStatus] = useState<PackageStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [offset, setOffset] = useState<string[]>(["0", "0", "0"]);
  const [rotate, setRotate] = useState<string[]>(["0", "0", "0"]);
  const [reading, setReading] = useState<PackageReading | null>(null);
  const [reader, setReader] = useState(false);

  const apply = useCallback((s: PackageStatus) => {
    setStatus(s);
    setOffset(s.placement.offset.map(String));
    setRotate(s.placement.rotate.map(String));
  }, []);

  useEffect(() => {
    let cancelled = false;
    getPackage(projectId).then((s) => { if (!cancelled) apply(s); }).catch((e) => { if (!cancelled) setError(e instanceof Error ? e.message : "Could not load the package."); });
    return () => { cancelled = true; };
  }, [projectId, revision, apply]);

  async function run(action: () => Promise<PackageStatus>) {
    setBusy(true);
    setError(null);
    try {
      apply(await action());
    } catch (e) {
      setError(e instanceof ApiError || e instanceof Error ? e.message : "Something went wrong.");
    } finally {
      setBusy(false);
    }
  }

  function vec(texts: string[], label: string): Vec3 | null {
    const nums = texts.map(parseNum);
    if (nums.some((n) => n === null)) {
      setError(`${label}: every field must be a number.`);
      return null;
    }
    return nums as Vec3;
  }

  async function readDatasheet() {
    setReader(true);
    setError(null);
    try {
      setReading(await readFootprint(projectId));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not read the datasheet.");
    } finally {
      setReader(false);
    }
  }

  function savePlacement() {
    const o = vec(offset, "Offset");
    const r = vec(rotate, "Rotation");
    if (o && r) void run(() => setPlacement(projectId, { offset: o, rotate: r }));
  }

  if (!status) return <Card><div className="label-eyebrow mb-2">Part package</div><p className="text-sm text-neutral-400">{error ?? "Loading…"}</p></Card>;

  return (
    <Card>
      <div className="label-eyebrow mb-3">Part package: symbol + footprint + 3D</div>
      <ol className="mb-4 space-y-1.5 text-[13px]">
        <li className="text-ok-300">&#10003; Symbol ({status.has_symbol ? "ready" : "missing"})</li>
        <li className={status.footprint_name ? "text-ok-300" : "text-neutral-400"}>
          {status.footprint_name ? <>&#10003; Footprint: <span className="font-mono">{status.footprint_name}</span></> : <>&#9675; Footprint: generate one above, then press &quot;Use in package&quot;</>}
        </li>
        <li className={status.model ? "text-ok-300" : "text-neutral-400"}>
          {status.model ? <>&#10003; 3D model: <span className="font-mono">{status.model.original_name}</span> ({status.model.kind.toUpperCase()}{status.model.bbox_mm ? `, ${(status.model.bbox_mm[3] - status.model.bbox_mm[0]).toFixed(2)} x ${(status.model.bbox_mm[4] - status.model.bbox_mm[1]).toFixed(2)} x ${(status.model.bbox_mm[5] - status.model.bbox_mm[2]).toFixed(2)} mm` : ""})</> : <>&#9675; 3D model (optional)</>}
        </li>
      </ol>

      {status.warnings.length > 0 && (
        <ul className="mb-4 space-y-1" aria-label="Package checks">
          {status.warnings.map((w, i) => <li key={i} className="text-[12px] text-confidence-medium">&#9888; {w}</li>)}
        </ul>
      )}

      <div className="mb-4" data-testid="package-reader">
        <Button size="sm" variant="secondary" disabled={busy || reader} onClick={() => void readDatasheet()}>
          {reader ? "Reading the datasheet…" : "Read package from datasheet"}
        </Button>
        {reading && (
          <div className="mt-2 space-y-2">
            {reading.candidates.map((c) => (
              <div key={c.label} className="rounded-md border border-ink-600 bg-ink-800/50 p-2.5 text-[12px] text-neutral-300">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-mono text-[13px] text-neutral-100">{c.label}</span>
                  <Button size="sm" disabled={busy} onClick={() => void run(() => setPackageFootprint(projectId, c.spec))}>Use this</Button>
                </div>
                <ul className="mt-1.5 space-y-0.5">
                  {Object.entries(c.evidence).filter(([, q]) => q).map(([k, q]) => (
                    <li key={k}><span className="text-neutral-500">{k.replace("_", " ")}{c.spec[k as keyof typeof c.spec] !== undefined && k !== "family" ? ` ${String(c.spec[k as keyof typeof c.spec])} mm` : ""}</span> &ldquo;{q}&rdquo; <span className="text-neutral-500">({c.sources[k]})</span></li>
                  ))}
                  {c.notes.map((n, i) => <li key={"n" + i} className="text-confidence-medium">&#9888; {n}</li>)}
                </ul>
              </div>
            ))}
            {reading.notes.map((n, i) => <p key={i} className="text-[12px] text-neutral-400">{n}</p>)}
            {reading.dropped > 0 && <p className="text-[11px] text-neutral-500">{reading.dropped} AI value(s) were discarded because the datasheet text did not support them.</p>}
            <p className="text-[11px] text-neutral-500">Suggestions only: check them against the datasheet drawing before ordering boards.</p>
          </div>
        )}
      </div>

      <div className="mb-4 rounded-xl border border-ink-600 bg-ink-800/50 p-3" data-testid="model-generator">
        <div className="mb-1 text-[13px] font-semibold text-neutral-100">Generate the 3D model</div>
        <p className="mb-2 text-[12px] leading-relaxed text-neutral-400">Builds the package body, leads and pin 1 marker from your footprint, so the pins line up with the pads. Saved as a STEP file and linked in the package.</p>
        <Button size="sm" disabled={busy || !status.footprint_name} data-testid="panel-generate-model" onClick={() => void run(() => generateModel(projectId))}>
          {status.model?.generated ? (status.model_stale ? "Rebuild (footprint changed)" : "Rebuild 3D model") : "Generate 3D model from footprint"}
        </Button>
        {!status.footprint_name && <span className="ml-2 text-[11px] text-neutral-500">Choose a footprint first.</span>}
        {status.model?.generated && status.model.notes?.map((n, i) => <p key={i} className="mt-2 text-[11px] leading-snug text-confidence-medium">&#9888; {n}</p>)}
      </div>

      <label className="mb-3 block text-[12px] text-neutral-400">
        Or use your own 3D model (.step, .stp or .wrl)
        <input
          type="file" accept=".step,.stp,.wrl" aria-label="3D model file" disabled={busy || !status.footprint_name}
          onChange={(e) => { const f = e.target.files?.[0]; if (f) void run(() => uploadModel(projectId, f)); e.target.value = ""; }}
          className="mt-1 block w-full text-[12px] text-neutral-300 file:mr-3 file:rounded-md file:border file:border-ink-600 file:bg-ink-900 file:px-3 file:py-1.5 file:text-neutral-200"
        />
        {!status.footprint_name && <span className="mt-1 block text-[11px] text-neutral-500">Choose a footprint first.</span>}
      </label>

      {status.model && (
        <div className="mb-4 space-y-3">
          <div className="grid grid-cols-3 gap-2">
            {AXES.map((a, i) => (
              <label key={a} className="text-[11px] text-neutral-400">Offset {a} (mm)
                <Input aria-label={`Offset ${a}`} inputMode="decimal" value={offset[i]} onChange={(e) => setOffset((o) => o.map((v, j) => (j === i ? e.target.value : v)))} />
              </label>
            ))}
            {AXES.map((a, i) => (
              <label key={"r" + a} className="text-[11px] text-neutral-400">Rotate {a} (deg)
                <Input aria-label={`Rotate ${a}`} inputMode="decimal" value={rotate[i]} onChange={(e) => setRotate((o) => o.map((v, j) => (j === i ? e.target.value : v)))} />
              </label>
            ))}
          </div>
          <div className="flex flex-wrap gap-2">
            <Button size="sm" variant="secondary" disabled={busy || !status.fit?.suggested_offset} onClick={() => void run(() => setPlacement(projectId, { auto_align: true }))}>Auto-align to pads</Button>
            <Button size="sm" variant="secondary" disabled={busy} onClick={savePlacement}>Save placement</Button>
            <Button size="sm" variant="secondary" disabled={busy} onClick={() => void run(() => deleteModel(projectId))}>Remove model</Button>
          </div>
        </div>
      )}

      {error && <p className="mb-3 text-sm text-confidence-low" role="alert">{error}</p>}

      {status.ready ? (
        <a href={packageDownloadUrl(projectId)} download className="block rounded-md bg-accent-500 px-4 py-2 text-center text-sm font-semibold text-on-accent hover:bg-accent-400">Download part package (.zip)</a>
      ) : (
        <p className="text-[12px] text-neutral-500">{status.footprint_name ? "Fix the checks above to enable the download." : "Add a footprint to enable the package download."}</p>
      )}
      <p className="mt-3 text-[11px] leading-relaxed text-neutral-500">Unzip into your KiCad project folder. The symbol&apos;s Footprint field and the 3D model path are already linked. Check the 3D placement in KiCad&apos;s 3D viewer.</p>
    </Card>
  );
}
