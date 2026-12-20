"use client";

import { useEffect, useMemo, useState } from "react";
import { ApiError } from "@/lib/api";
import {
  FAMILY_FIELDS, generateFootprint, suggestFamilies,
  type FamilyInfo, type FootprintRequest, type FootprintResult, type OverrideKey,
} from "@/lib/footprintApi";
import { Card } from "@/components/ui/Card";
import { Button } from "@/components/ui/Button";
import { Input } from "@/components/ui/Input";
import { Select } from "@/components/ui/Select";
import { setPackageFootprint } from "@/lib/packageApi";

interface Props {
  /** Number of pins on the symbol; used as the starting lead count. */
  pinCount: number;
  partNumber: string;
  /** When given, a generated footprint can be saved into this part's package. */
  projectId?: string;
  onSavedToPackage?: () => void;
}

const COLORS = { copper: "var(--cv-cu)", paste: "var(--cv-paste)", silk: "var(--cv-silk)", fab: "var(--cv-fab)", court: "var(--cv-court)" };

export function FootprintPreview({ fp, className = "h-72" }: { fp: FootprintResult; className?: string }) {
  const [x0, y0, x1, y1] = fp.courtyard;
  const pad = 0.8;
  const vb = `${x0 - pad} ${y0 - pad} ${x1 - x0 + 2 * pad} ${y1 - y0 + 2 * pad}`;
  const lineColor = (layer: string) => (layer === "F.SilkS" ? COLORS.silk : COLORS.fab);
  return (
    <svg viewBox={vb} className={`${className} w-full rounded-md bg-[var(--cv-bg)]`} role="img" aria-label={`Footprint preview ${fp.name}`}>
      <rect x={x0} y={y0} width={x1 - x0} height={y1 - y0} fill="none" stroke={COLORS.court} strokeWidth={0.05} strokeDasharray="0.3 0.2" />
      {fp.lines.map((l, i) => (
        <line key={i} x1={l.x1} y1={l.y1} x2={l.x2} y2={l.y2} stroke={lineColor(l.layer)} strokeWidth={Math.max(l.width, 0.08)} strokeLinecap="round" />
      ))}
      {fp.circles.map((c, i) => (
        <circle key={i} cx={c.cx} cy={c.cy} r={c.radius} fill={COLORS.silk} />
      ))}
      {fp.pads.map((p, i) => {
        const isPaste = p.layers?.length === 1 && p.layers[0] === "F.Paste";
        const rx = p.shape === "oval" ? Math.min(p.width, p.height) / 2 : p.shape === "roundrect" ? Math.min(p.width, p.height) * 0.25 : 0;
        return (
          <g key={i}>
            <rect
              x={p.x - p.width / 2} y={p.y - p.height / 2} width={p.width} height={p.height} rx={rx}
              fill={isPaste ? "none" : COLORS.copper} fillOpacity={0.85}
              stroke={isPaste ? COLORS.paste : "none"} strokeWidth={0.04}
            />
            {p.drill ? <circle cx={p.x} cy={p.y} r={p.drill / 2} fill="var(--cv-hole)" /> : null}
            {p.number && !isPaste && Math.min(p.width, p.height) >= 0.25 ? (
              <text x={p.x} y={p.y} fontSize={Math.min(0.6, Math.min(p.width, p.height) * 0.7)} fill="#fff" textAnchor="middle" dominantBaseline="central" style={{ pointerEvents: "none" }}>
                {p.number}
              </text>
            ) : null}
          </g>
        );
      })}
    </svg>
  );
}

export function FootprintPanel({ pinCount, partNumber, projectId, onSavedToPackage }: Props) {
  const [count, setCount] = useState<number>(pinCount);
  const [suggested, setSuggested] = useState<FamilyInfo[]>([]);
  const [family, setFamily] = useState<string>("");
  const [overrides, setOverrides] = useState<Partial<Record<OverrideKey, string>>>({});
  const [result, setResult] = useState<FootprintResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [lastReq, setLastReq] = useState<FootprintRequest | null>(null);
  const [saved, setSaved] = useState<string | null>(null);

  useEffect(() => {
    if (!Number.isInteger(count) || count < 1) { setSuggested([]); return; }
    let cancelled = false;
    suggestFamilies(count)
      .then((list) => {
        if (cancelled) return;
        setSuggested(list);
        setFamily((current) => (list.some((f) => f.key === current) ? current : list[0]?.key ?? ""));
      })
      .catch(() => { if (!cancelled) setSuggested([]); });
    return () => { cancelled = true; };
  }, [count]);

  const fields = useMemo(() => FAMILY_FIELDS[family] ?? [], [family]);

  async function handleGenerate() {
    setBusy(true);
    setError(null);
    try {
      const req: FootprintRequest = { family, pin_count: count, part_number: partNumber };
      for (const f of fields) {
        const raw = overrides[f.key];
        if (raw !== undefined && raw.trim() !== "") {
          const value = Number(raw);
          if (!Number.isFinite(value)) throw new ApiError(422, `${f.label} must be a number`);
          req[f.key] = value;
        }
      }
      setResult(await generateFootprint(req));
      setLastReq(req);
      setSaved(null);
    } catch (err) {
      setResult(null);
      setError(err instanceof ApiError ? err.message : "Could not generate the footprint.");
    } finally {
      setBusy(false);
    }
  }

  async function handleUseInPackage() {
    if (!projectId || !lastReq) return;
    setError(null);
    try {
      await setPackageFootprint(projectId, lastReq);
      setSaved(`Saved to the part package: ${result?.name ?? ""}`);
      onSavedToPackage?.();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not save the footprint to the package.");
    }
  }

  function handleDownload() {
    if (!result) return;
    const url = URL.createObjectURL(new Blob([result.file_text], { type: "application/octet-stream" }));
    const a = document.createElement("a");
    a.href = url;
    a.download = result.filename;
    a.click();
    URL.revokeObjectURL(url);
  }

  return (
    <Card bracketed>
      <div className="label-eyebrow mb-3">Manual footprint designer (optional)</div>
      <div className="mb-3 grid grid-cols-2 gap-3">
        <label className="text-[12px] text-neutral-400">
          Lead count
          <Input type="number" min={1} value={Number.isFinite(count) ? count : ""} onChange={(e) => setCount(parseInt(e.target.value, 10))} />
        </label>
        <label className="text-[12px] text-neutral-400">
          Package
          <Select className="mt-0 w-full" value={family} onChange={(e) => { setFamily(e.target.value); setOverrides({}); setResult(null); }}>
            {suggested.length === 0 && <option value="">No standard package for this count</option>}
            {suggested.map((f) => <option key={f.key} value={f.key}>{f.label}</option>)}
          </Select>
        </label>
      </div>

      {fields.length > 0 && (
        <details className="mb-3">
          <summary className="cursor-pointer text-[12px] text-accent-300">Dimensions (mm) — leave blank to use the standard values</summary>
          <div className="mt-2 grid grid-cols-2 gap-2">
            {fields.map((f) => (
              <label key={f.key} className="text-[11px] text-neutral-400">
                {f.label}
                <Input inputMode="decimal" placeholder="auto" value={overrides[f.key] ?? ""} onChange={(e) => setOverrides((o) => ({ ...o, [f.key]: e.target.value }))} />
              </label>
            ))}
          </div>
        </details>
      )}

      <Button size="sm" className="w-full" onClick={handleGenerate} disabled={busy || !family}>
        {busy ? "Generating…" : "Generate footprint"}
      </Button>
      {error && <p className="mt-3 text-sm text-confidence-low">{error}</p>}

      {result && (
        <div className="mt-4 animate-fade-up">
          <FootprintPreview fp={result} />
          <p className="mt-2 font-mono text-[12px] text-neutral-300">{result.name}</p>
          {result.warnings.map((w, i) => <p key={i} className="mt-1 text-[12px] text-confidence-medium">{w}</p>)}
          <p className="mt-2 text-[11px] leading-relaxed text-neutral-500">
            Typical land pattern for this package. Compare it with the manufacturer&apos;s recommended land pattern before ordering boards.
          </p>
          <Button size="sm" variant="secondary" className="mt-3 w-full" onClick={handleDownload}>Download {result.filename}</Button>
          {projectId && (
            <>
              <Button size="sm" className="mt-2 w-full" onClick={handleUseInPackage}>Use in package</Button>
              {saved && <p className="mt-2 text-[12px] text-ok-300" role="status">{saved}</p>}
            </>
          )}
        </div>
      )}
    </Card>
  );
}
