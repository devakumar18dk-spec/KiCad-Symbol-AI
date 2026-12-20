"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { AppHeader } from "@/components/AppHeader";
import { FootprintCanvas, LAYERS, type LayerKey } from "@/components/FootprintCanvas";
import { Badge, Card } from "@/components/ui/Card";
import { Button } from "@/components/ui/Button";
import { ApiError } from "@/lib/api";
import {
  FAMILY_FIELDS, fetchFamilyOptions, generateFootprint, listFamilies,
  type Density, type FamilyInfo, type FamilyOptions, type FootprintRequest, type FootprintResult, type OverrideKey,
} from "@/lib/footprintApi";
import { padsToCsv } from "@/lib/padCsv";
import { cn } from "@/lib/utils";

const DEFAULT_PINS: Record<string, number> = {
  dip: 8, soic: 8, ssop: 16, tssop: 16, msop: 8, sot23: 3, qfp: 48, qfn: 16, dfn: 8, chip: 2, diode: 2, power: 3, header: 8,
};
const DENSITY: { key: Density; label: string; hint: string }[] = [
  { key: "least", label: "Least", hint: "IPC level C: smallest land, densest boards" },
  { key: "nominal", label: "Nominal", hint: "IPC level B: the normal choice" },
  { key: "most", label: "Most", hint: "IPC level A: biggest fillets, easiest hand-soldering" },
];

function download(name: string, text: string, type = "text/plain") {
  const url = URL.createObjectURL(new Blob([text], { type }));
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  URL.revokeObjectURL(url);
}

export default function FootprintEditorPage() {
  const [families, setFamilies] = useState<FamilyInfo[]>([]);
  const [options, setOptions] = useState<FamilyOptions>({});
  const [family, setFamily] = useState("soic");
  const [pins, setPins] = useState(8);
  const [density, setDensity] = useState<Density>("nominal");
  const [size, setSize] = useState("");
  const [variant, setVariant] = useState("");
  const [overrides, setOverrides] = useState<Partial<Record<OverrideKey, string>>>({});
  const [result, setResult] = useState<FootprintResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [visible, setVisible] = useState<Record<LayerKey, boolean>>({ copper: true, paste: true, silk: true, fab: true, court: true, labels: true });
  const [grid, setGrid] = useState(0.5);
  const [showText, setShowText] = useState(false);
  const seq = useRef(0);

  useEffect(() => {
    listFamilies().then(setFamilies).catch(() => setError("Could not reach the backend."));
    fetchFamilyOptions().then(setOptions).catch(() => undefined);
  }, []);

  const opt = options[family] ?? { sizes: [], variants: [] };
  const fields = useMemo(() => FAMILY_FIELDS[family] ?? [], [family]);

  function chooseFamily(key: string) {
    setFamily(key);
    setPins(DEFAULT_PINS[key] ?? 8);
    setSize("");
    setVariant("");
    setOverrides({});
  }
  function chooseSize(value: string) {
    setSize(value);
    const t = opt.sizes.find((s) => s.value === value);
    if (t?.pins) setPins(t.pins);
  }

  // Regenerate (debounced) whenever any input changes; ignore out-of-order replies.
  useEffect(() => {
    if (!Number.isInteger(pins) || pins < 1) return;
    const id = ++seq.current;
    const timer = setTimeout(async () => {
      const req: FootprintRequest = { family, pin_count: pins, density };
      if (size) req.size = size;
      if (variant) req.variant = variant;
      try {
        for (const f of fields) {
          const raw = overrides[f.key];
          if (raw !== undefined && raw.trim() !== "") {
            const v = Number(raw);
            if (!Number.isFinite(v)) throw new ApiError(422, `${f.label} must be a number`);
            req[f.key] = v;
          }
        }
        const r = await generateFootprint(req);
        if (id === seq.current) { setResult(r); setError(null); }
      } catch (e) {
        if (id === seq.current) setError(e instanceof ApiError ? e.message : "Could not generate the footprint.");
      }
    }, 250);
    return () => clearTimeout(timer);
  }, [family, pins, density, size, variant, overrides, fields]);

  const info = families.find((f) => f.key === family);
  const calc = result?.calc ?? null;

  return (
    <>
      <AppHeader compact />
      <main className="mx-auto max-w-7xl px-6 py-8">
        <div className="label-eyebrow mb-2 flex items-center gap-2"><span className="glow-dot" />Footprint editor</div>
        <h1 className="text-3xl font-semibold tracking-tight text-neutral-50">Footprint <span className="text-gradient-accent">forge</span></h1>
        <p className="mt-2 max-w-2xl text-[14px] text-neutral-400">
          IPC-7351B land patterns from datasheet dimension tables. Pick a package, choose a density, and check the
          calculation behind every pad. Estimated dimensions are flagged &mdash; always compare with the manufacturer&apos;s land pattern.
        </p>

        <div className="mt-6 grid gap-5 lg:grid-cols-[300px_1fr_300px]">
          {/* ---------- controls */}
          <Card className="space-y-4 self-start">
            <label className="block text-[12px] text-neutral-400">
              <span className="label-eyebrow">Package family</span>
              <select aria-label="Package family" value={family} onChange={(e) => chooseFamily(e.target.value)}
                className="mt-1 w-full rounded-md border border-ink-600 bg-ink-900/80 px-2 py-2 text-sm text-neutral-100">
                {families.map((f) => <option key={f.key} value={f.key}>{f.label}</option>)}
              </select>
              {info && <span className="mt-1 block text-[11px] text-neutral-500">Pins: {info.pin_counts}</span>}
            </label>

            {opt.sizes.length > 0 && (
              <label className="block text-[12px] text-neutral-400">
                <span className="label-eyebrow">{family === "chip" ? "Size" : "Package"}</span>
                <select aria-label="Size" value={size} onChange={(e) => chooseSize(e.target.value)}
                  className="mt-1 w-full rounded-md border border-ink-600 bg-ink-900/80 px-2 py-2 text-sm text-neutral-100">
                  <option value="">Default</option>
                  {opt.sizes.map((s) => <option key={s.value} value={s.value}>{s.label}{s.pins ? ` (${s.pins} pin)` : ""}</option>)}
                </select>
              </label>
            )}
            {opt.variants.length > 0 && (
              <label className="block text-[12px] text-neutral-400">
                <span className="label-eyebrow">{family === "chip" ? "Component" : family === "header" ? "Rows" : "Variant"}</span>
                <select aria-label="Variant" value={variant} onChange={(e) => setVariant(e.target.value)}
                  className="mt-1 w-full rounded-md border border-ink-600 bg-ink-900/80 px-2 py-2 text-sm text-neutral-100">
                  <option value="">Default</option>
                  {opt.variants.map((s) => <option key={s.value} value={s.value}>{s.label}</option>)}
                </select>
              </label>
            )}

            <label className="block text-[12px] text-neutral-400">
              <span className="label-eyebrow">Pin count</span>
              <input aria-label="Pin count" type="number" min={1} value={Number.isFinite(pins) ? pins : ""}
                onChange={(e) => setPins(parseInt(e.target.value, 10))}
                className="mt-1 w-full rounded-md border border-ink-600 bg-ink-900/80 px-2 py-2 font-mono text-sm text-neutral-100" />
            </label>

            <div>
              <span className="label-eyebrow">Density (IPC-7351)</span>
              <div className="mt-1 grid grid-cols-3 gap-1" role="radiogroup" aria-label="Density">
                {DENSITY.map((d) => (
                  <button key={d.key} type="button" role="radio" aria-checked={density === d.key} title={d.hint}
                    onClick={() => setDensity(d.key)}
                    className={cn("rounded-md border px-2 py-1.5 font-mono text-[11px] uppercase transition-colors",
                      density === d.key ? "border-accent-400 bg-accent-500/15 text-accent-300" : "border-ink-600 text-neutral-400 hover:text-accent-300")}>
                    {d.label}
                  </button>
                ))}
              </div>
            </div>

            {fields.length > 0 && (
              <details open>
                <summary className="cursor-pointer text-[12px] text-accent-300">Datasheet dimensions (mm)</summary>
                <p className="mt-1 text-[11px] text-neutral-500">Blank = catalog value. &ldquo;Lead span &plusmn; tol&rdquo; only applies together with a lead span.</p>
                <div className="mt-2 grid grid-cols-2 gap-2">
                  {fields.map((f) => (
                    <label key={f.key} className="text-[11px] text-neutral-400">
                      {f.label}
                      <input aria-label={f.label} inputMode="decimal" placeholder="auto" value={overrides[f.key] ?? ""}
                        onChange={(e) => setOverrides((o) => ({ ...o, [f.key]: e.target.value }))}
                        className="mt-0.5 w-full rounded-md border border-ink-600 bg-ink-900/80 px-2 py-1.5 font-mono text-sm text-neutral-100 placeholder:text-neutral-600" />
                    </label>
                  ))}
                </div>
              </details>
            )}
          </Card>

          {/* ---------- canvas */}
          <div className="min-w-0 space-y-3">
            {error && <p role="alert" data-testid="fp-error" className="rounded border border-confidence-low/40 bg-confidence-low/5 p-3 font-mono text-[12px] text-confidence-low">{error}</p>}
            {result && (
              <>
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-mono text-sm text-neutral-100" data-testid="fp-name">{result.name}</span>
                  {calc && <Badge tone={calc.source === "estimated" ? "medium" : "accent"}>{calc.source}</Badge>}
                </div>
                <FootprintCanvas key={result.name} fp={result} visible={visible} grid={grid} />
                <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
                  {LAYERS.map((l) => (
                    <label key={l.key} className="flex items-center gap-1.5 font-mono text-[11px] text-neutral-300">
                      <input type="checkbox" checked={visible[l.key]} onChange={() => setVisible((v) => ({ ...v, [l.key]: !v[l.key] }))} aria-label={`Layer ${l.label}`} />
                      <span className="h-2 w-2 rounded-full" style={{ background: l.color }} />{l.label}
                    </label>
                  ))}
                  <label className="ml-auto flex items-center gap-1.5 font-mono text-[11px] text-neutral-300">
                    Grid
                    <select aria-label="Grid" value={grid} onChange={(e) => setGrid(Number(e.target.value))} className="rounded border border-ink-600 bg-ink-900 px-1 py-0.5">
                      {[0.05, 0.1, 0.25, 0.5, 1].map((g) => <option key={g} value={g}>{g} mm</option>)}
                    </select>
                  </label>
                </div>
              </>
            )}
          </div>

          {/* ---------- properties */}
          <Card className="space-y-3 self-start">
            <div className="label-eyebrow">Properties &amp; checks</div>
            {!result && <p className="text-[12px] text-neutral-500">Generating&hellip;</p>}
            {result && (
              <>
                <dl className="grid grid-cols-2 gap-x-3 gap-y-1 font-mono text-[12px]" data-testid="fp-props">
                  <dt className="text-neutral-500">Pads</dt><dd className="text-right">{result.pads.length}</dd>
                  <dt className="text-neutral-500">Courtyard</dt>
                  <dd className="text-right">{(result.courtyard[2] - result.courtyard[0]).toFixed(2)} &times; {(result.courtyard[3] - result.courtyard[1]).toFixed(2)}</dd>
                  {calc && (
                    <>
                      <dt className="text-neutral-500">Standard</dt><dd className="text-right">{calc.standard}</dd>
                      <dt className="text-neutral-500">Density</dt><dd className="text-right">{calc.density}</dd>
                      <dt className="text-neutral-500">Zmax</dt><dd className="text-right" data-testid="fp-zmax">{calc.zmax}</dd>
                      <dt className="text-neutral-500">Gmin</dt><dd className="text-right" data-testid="fp-gmin">{calc.gmin}</dd>
                      <dt className="text-neutral-500">Xmax</dt><dd className="text-right">{calc.xmax}</dd>
                      <dt className="text-neutral-500">Pad centre</dt><dd className="text-right">{calc.pad_centre}</dd>
                      <dt className="text-neutral-500">Pad length</dt><dd className="text-right">{calc.pad_length}</dd>
                    </>
                  )}
                </dl>
                {calc?.reference && <p className="text-[11px] text-neutral-500">Dimensions from: {calc.reference}</p>}
                {result.warnings.map((w, i) => <p key={i} className="rounded bg-confidence-medium/10 p-2 text-[12px] text-confidence-medium">{w}</p>)}
                <div className="space-y-2 pt-1">
                  <Button size="sm" className="w-full" onClick={() => download(result.filename, result.file_text, "application/octet-stream")}>Download .kicad_mod</Button>
                  <Button size="sm" variant="secondary" className="w-full" onClick={() => download(`${result.name}_pads.csv`, padsToCsv(result.pads), "text/csv")}>Pad table CSV</Button>
                  <Button size="sm" variant="secondary" className="w-full" onClick={() => setShowText((s) => !s)}>{showText ? "Hide" : "Show"} .kicad_mod text</Button>
                </div>
              </>
            )}
          </Card>
        </div>

        {result && (
          <section className="mt-6">
            <Card>
              <div className="label-eyebrow mb-2">Pad coordinate matrix (mm, KiCad axes: +y down)</div>
              <div className="max-h-72 overflow-auto">
                <table className="w-full font-mono text-[12px]" data-testid="pad-table">
                  <thead className="sticky top-0 bg-ink-800 text-left text-neutral-500">
                    <tr><th className="py-1 pr-3">Pad</th><th className="pr-3">Type</th><th className="pr-3">Shape</th><th className="pr-3 text-right">X</th><th className="pr-3 text-right">Y</th><th className="pr-3 text-right">W</th><th className="pr-3 text-right">H</th><th className="text-right">Drill</th></tr>
                  </thead>
                  <tbody>
                    {result.pads.map((p, i) => (
                      <tr key={i} className="border-t border-ink-700/60">
                        <td className="py-0.5 pr-3">{p.number || "–"}{p.layers?.length === 1 ? " (paste)" : ""}</td><td className="pr-3">{p.kind}</td><td className="pr-3">{p.shape}</td>
                        <td className="pr-3 text-right">{p.x.toFixed(3)}</td><td className="pr-3 text-right">{p.y.toFixed(3)}</td>
                        <td className="pr-3 text-right">{p.width.toFixed(3)}</td><td className="pr-3 text-right">{p.height.toFixed(3)}</td>
                        <td className="text-right">{p.drill ? p.drill.toFixed(2) : ""}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>
            {showText && <pre className="mt-4 max-h-96 overflow-auto rounded-md border border-ink-700 bg-ink-900 p-3 font-mono text-[11px] text-neutral-300" data-testid="kicad-text">{result.file_text}</pre>}
          </section>
        )}
      </main>
    </>
  );
}
