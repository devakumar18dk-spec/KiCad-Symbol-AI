"use client";

import { useMemo, useState } from "react";
import { ApiError } from "@/lib/api";
import { runCalculator, type CalcDef, type CalcOutput } from "@/lib/calculatorsApi";
import { cn } from "@/lib/utils";
import { CalcModel3D } from "@/components/CalcModel3D";

function fmt(v: number | string): string {
  if (typeof v === "string") return v;
  if (Number.isInteger(v)) return String(v);
  return Number(v.toPrecision(5)).toString();
}

export function CalculatorCard({ calc, hue = "var(--toy-copper)", hueHex = 0xd6541c, flash = false }: { calc: CalcDef; hue?: string; hueHex?: number; flash?: boolean }) {
  const [values, setValues] = useState<Record<string, string>>(
    () => Object.fromEntries(calc.inputs.map((i) => [i.key, String(i.default)]))
  );
  const [out, setOut] = useState<CalcOutput[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [resultKey, setResultKey] = useState(0);

  const numeric = useMemo(() => Object.fromEntries(calc.inputs.map((i) => [i.key, i.options.length ? values[i.key] : (Number(values[i.key]) || 0)])), [calc.inputs, values]);

  async function run() {
    setBusy(true);
    setErr(null);
    try {
      const payload: Record<string, number | string> = {};
      for (const i of calc.inputs) {
        const raw = values[i.key];
        payload[i.key] = i.options.length ? raw : Number(raw);
      }
      setOut(await runCalculator(calc.id, payload));
      setResultKey((k) => k + 1);
    } catch (e) {
      setOut(null);
      setErr(e instanceof ApiError ? e.message : "Calculation failed.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <article id={`calc-card-${calc.id}`} className={cn("toy-card", flash && "toy-flash")} style={{ ["--h" as string]: hue }} data-testid={`calc-${calc.id}`}>
      <div className="toy-head">
        <span className="toy-pin1" />
        <h2 className="relative z-[1] text-[15px] font-bold">{calc.title}</h2>
        {calc.standard !== "—" && <span className="relative z-[1] ml-auto rounded-full border-2 border-white/60 bg-black/15 px-2 py-px text-[11px] font-bold">{calc.standard}</span>}
      </div>
      <div className="flex flex-1 flex-col gap-4 p-4">
        <CalcModel3D id={calc.id} hue={hueHex} values={numeric} outs={out} resultKey={resultKey} />
        <p className="text-[13px] leading-relaxed text-neutral-400">{calc.summary}</p>
        <form
          className="grid grid-cols-2 gap-3"
          onSubmit={(e) => { e.preventDefault(); void run(); }}
        >
          {calc.inputs.map((i) => (
            <label key={i.key} className="flex flex-col gap-1" title={i.hint || undefined}>
              <span className="text-[12px] font-semibold text-neutral-300">{i.label}{i.unit && <span className="font-normal text-neutral-500"> ({i.unit})</span>}</span>
              {i.options.length ? (
                <select
                  aria-label={i.label}
                  value={values[i.key]}
                  onChange={(e) => setValues({ ...values, [i.key]: e.target.value })}
                  className="toy-field text-sm"
                >
                  {i.options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
                </select>
              ) : (
                <input
                  aria-label={i.label}
                  type="number"
                  step="any"
                  value={values[i.key]}
                  min={i.min ?? undefined}
                  max={i.max ?? undefined}
                  onChange={(e) => setValues({ ...values, [i.key]: e.target.value })}
                  className="toy-field font-mono text-sm"
                />
              )}
            </label>
          ))}
          <div className="col-span-2 pt-1">
            <button type="submit" disabled={busy} className="candy">
              {busy ? "Calculating…" : "Calculate"}
            </button>
          </div>
        </form>

        {err && <p role="alert" className="rounded-xl border-2 border-confidence-low/50 bg-confidence-low/10 p-2 font-mono text-[12px] text-confidence-low">{err}</p>}

        {out && (
          <ul className="divide-y-2 divide-dashed divide-ink-700 overflow-hidden rounded-2xl border-2 bg-ink-950" style={{ borderColor: "color-mix(in srgb, rgb(var(--h)) 45%, rgb(var(--ink-600)))" }} data-testid={`calc-${calc.id}-results`}>
            {out.map((o, n) => (
              <li key={`${n}-${o.label}`} className="flex flex-col gap-0.5 px-3 py-2">
                <div className="flex items-baseline justify-between gap-2">
                  <span className="text-[12px] text-neutral-400">{o.label}</span>
                  <span className="flex items-center gap-2">
                    <span className="font-mono text-sm font-semibold text-neutral-50">{fmt(o.value)} {o.unit}</span>
                    {o.status && <span className="toy-pill" data-status={o.status} style={{ ["--pc" as string]: o.status === "pass" ? "rgb(var(--toy-teal))" : o.status === "warn" ? "rgb(196 130 12)" : "rgb(206 60 52)" }}>{o.status}</span>}
                  </span>
                </div>
                {o.note && <span className="text-[11px] text-neutral-500">{o.note}</span>}
              </li>
            ))}
          </ul>
        )}

        <p className="mt-auto rounded-xl border-2 border-dashed border-ink-600 bg-ink-950 px-2.5 py-1.5 font-mono text-[11px] text-neutral-400">{calc.formula}</p>
      </div>
    </article>
  );
}
