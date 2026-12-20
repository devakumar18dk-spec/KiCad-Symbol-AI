"use client";

import { useState } from "react";
import type { Pin, SymbolModel } from "@/lib/types";
import { Card } from "@/components/ui/Card";
import { Button } from "@/components/ui/Button";
import { Select } from "@/components/ui/Select";
import { applySplit, suggestSplit, type SplitStrategy } from "@/lib/unitsApi";

const STRATEGY_LABELS: [SplitStrategy, string][] = [
  ["gates", "Repeated gates (op-amps, logic)"],
  ["power", "Power pins in own unit"],
  ["chunks", "Large part: chunks of pins"],
  ["none", "Single unit"],
];

interface UnitPanelProps {
  symbol: SymbolModel;
  activeUnit: number;
  onActiveUnit: (u: number) => void;
  onApply: (pins: Pin[]) => void;
}

export function UnitPanel({ symbol, activeUnit, onActiveUnit, onApply }: UnitPanelProps) {
  const [strategy, setStrategy] = useState<SplitStrategy>("gates");
  const [maxPins, setMaxPins] = useState(32);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ text: string; tone: "ok" | "info" | "error" } | null>(null);

  const units = symbol.units ?? [{ unit: 1, width: symbol.body_width, height: symbol.body_height }];
  const counts = new Map<number, number>();
  for (const p of symbol.pins) counts.set(p.unit ?? 1, (counts.get(p.unit ?? 1) ?? 0) + 1);

  async function handleSplit() {
    setBusy(true);
    setMessage(null);
    try {
      const result = await suggestSplit(symbol.pins, strategy, maxPins);
      if (!result.changed && strategy !== "none") {
        setMessage({ text: result.note, tone: "info" });
      } else {
        onApply(applySplit(symbol.pins, result.assignments));
        onActiveUnit(1);
        setMessage({ text: result.note, tone: "ok" });
      }
    } catch (err) {
      setMessage({ text: err instanceof Error ? err.message : "Could not split the part.", tone: "error" });
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card>
      <div className="label-eyebrow mb-3">Units</div>
      <div className="mb-3 flex flex-wrap gap-1.5" role="tablist" aria-label="Units">
        {units.map((u) => (
          <button
            key={u.unit}
            type="button"
            role="tab"
            aria-selected={activeUnit === u.unit}
            onClick={() => onActiveUnit(u.unit)}
            className={
              "rounded-md border px-2.5 py-1 font-mono text-[12px] transition-colors " +
              (activeUnit === u.unit ? "border-accent-500 bg-accent-500 text-on-accent" : "border-ink-700 text-neutral-400 hover:text-accent-300")
            }
          >
            Unit {u.unit} <span className="opacity-70">({counts.get(u.unit) ?? 0})</span>
          </button>
        ))}
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <Select aria-label="Split strategy" value={strategy} onChange={(e) => setStrategy(e.target.value as SplitStrategy)} className="py-1.5 text-[13px]">
          {STRATEGY_LABELS.map(([k, label]) => (
            <option key={k} value={k}>{label}</option>
          ))}
        </Select>
        {strategy === "chunks" && (
          <input
            aria-label="Max pins per unit"
            type="number"
            min={2}
            max={500}
            value={maxPins}
            onChange={(e) => setMaxPins(Math.max(2, Math.min(500, Number(e.target.value) || 32)))}
            className="w-20 rounded-md border border-ink-700 bg-ink-900 px-2 py-1.5 font-mono text-[13px] text-neutral-200"
          />
        )}
        <Button type="button" size="sm" variant="secondary" onClick={handleSplit} disabled={busy}>
          {busy ? "Splitting…" : "Auto-split"}
        </Button>
      </div>
      {message && (
        <p className={"mt-3 font-mono text-[12px] " + (message.tone === "error" ? "text-confidence-low" : message.tone === "ok" ? "text-ok-300" : "text-neutral-400")} role="status">
          {message.text}
        </p>
      )}
      {units.length > 1 && (
        <p className="mt-3 text-[12px] text-neutral-500">
          KiCad: separate units. EAGLE: one gate per unit. EasyEDA has no units, so they are drawn side by side in one symbol.
        </p>
      )}
    </Card>
  );
}
