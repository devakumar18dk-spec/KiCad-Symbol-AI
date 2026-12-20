"use client";

import { useState } from "react";
import type { Pin, PinSide, PinType } from "@/lib/types";
import { PIN_SIDES, PIN_TYPES, emptyPin } from "@/lib/types";
import { Badge } from "@/components/ui/Card";
import { Button } from "@/components/ui/Button";
import { Input } from "@/components/ui/Input";
import { Select } from "@/components/ui/Select";
import { cn, confidenceLevel, formatPercent, PIN_SOURCE_LABELS, PIN_TYPE_LABELS } from "@/lib/utils";

interface PinTableProps {
  pins: Pin[];
  onChange: (pins: Pin[]) => void;
  selectedPinNumber?: string | null;
  onSelectPin?: (n: string | null) => void;
}

export function PinTable({ pins, onChange, selectedPinNumber, onSelectPin }: PinTableProps) {
  function updateAt(index: number, patch: Partial<Pin>) {
    onChange(pins.map((p, i) => (i === index ? { ...p, ...patch, source: p.source === "manual" ? "manual" : "merged" } : p)));
  }

  function removeAt(index: number) {
    onChange(pins.filter((_, i) => i !== index));
    if (selectedPinNumber === pins[index]?.number) onSelectPin?.(null);
  }

  function addPin() {
    onChange([...pins, emptyPin(pins.length)]);
  }

  const lowConfidenceCount = pins.filter((p) => p.confidence < 0.6).length;
  const [onlyReview, setOnlyReview] = useState(false);
  const shown = pins.map((pin, index) => ({ pin, index })).filter(({ pin }) => !onlyReview || pin.confidence < 0.6);
  const cell = "px-1.5 py-1";

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="mb-2 flex shrink-0 items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <span className="font-mono text-[12px] text-neutral-300">{pins.length} pins</span>
          {lowConfidenceCount > 0 ? (
            <button
              type="button" aria-pressed={onlyReview} onClick={() => setOnlyReview((v) => !v)}
              className={cn("rounded-sm px-1.5 py-0.5 font-mono text-[11px] ring-1 ring-inset transition-colors",
                onlyReview ? "bg-confidence-low text-ink-950 ring-confidence-low" : "bg-confidence-low/15 text-confidence-low ring-confidence-low/30 hover:bg-confidence-low/25")}
            >
              {lowConfidenceCount} need review{onlyReview ? " (showing)" : ""}
            </button>
          ) : (
            <span className="font-mono text-[11px] text-ok-300">all pins confident</span>
          )}
        </div>
        <Button type="button" variant="ghost" size="sm" onClick={addPin}>+ Add pin</Button>
      </div>

      <div className="min-h-0 flex-1 overflow-auto rounded-md border border-ink-700/70">
        <table className="w-full min-w-[620px] border-collapse text-sm">
          <thead className="sticky top-0 z-10">
            <tr className="border-b border-ink-700/70 bg-ink-900 text-left font-mono text-[11px] text-neutral-500">
              <th className="px-2 py-1.5 font-medium">#</th>
              <th className="px-2 py-1.5 font-medium">Name</th>
              <th className="px-2 py-1.5 font-medium">Type</th>
              <th className="px-2 py-1.5 font-medium">Unit</th>
              <th className="px-2 py-1.5 font-medium">Side</th>
              <th className="px-2 py-1.5 font-medium">Confidence</th>
              <th className="px-2 py-1.5 font-medium">Source</th>
              <th className="px-2 py-1.5" />
            </tr>
          </thead>
          <tbody>
            {shown.map(({ pin, index }) => {
              const isSelected = selectedPinNumber === pin.number;
              const level = confidenceLevel(pin.confidence);
              return (
                <tr
                  key={index}
                  onClick={() => onSelectPin?.(isSelected ? null : pin.number)}
                  className={cn("cursor-pointer border-b border-ink-800/80 transition-colors last:border-b-0", isSelected ? "bg-accent-500/10" : "hover:bg-ink-800/40")}
                >
                  <td className={cell}>
                    <Input value={pin.number} onChange={(e) => updateAt(index, { number: e.target.value })} onClick={(e) => e.stopPropagation()} className="w-14 px-2 py-1 font-mono" />
                  </td>
                  <td className={cell}>
                    <Input value={pin.name} onChange={(e) => updateAt(index, { name: e.target.value })} onClick={(e) => e.stopPropagation()} className="w-28 px-2 py-1 font-mono" placeholder="unnamed" />
                  </td>
                  <td className={cell}>
                    <Select aria-label={`Type of pin ${pin.number}`} value={pin.type} onChange={(e) => updateAt(index, { type: e.target.value as PinType })} onClick={(e) => e.stopPropagation()} className="py-1 text-[13px]">
                      {PIN_TYPES.map((t) => (
                        <option key={t} value={t}>{PIN_TYPE_LABELS[t]}</option>
                      ))}
                    </Select>
                  </td>
                  <td className={cell}>
                    <Input
                      type="number" min={1} max={64} aria-label={`Unit of pin ${pin.number}`}
                      value={pin.unit ?? 1}
                      onChange={(e) => updateAt(index, { unit: Math.max(1, Math.min(64, Math.floor(Number(e.target.value)) || 1)) })}
                      onClick={(e) => e.stopPropagation()} className="w-14 px-2 py-1 font-mono"
                    />
                  </td>
                  <td className={cell}>
                    <Select value={pin.side} onChange={(e) => updateAt(index, { side: e.target.value as PinSide })} onClick={(e) => e.stopPropagation()} className="py-1 text-[13px] capitalize">
                      {PIN_SIDES.map((s) => (
                        <option key={s} value={s} className="capitalize">{s}</option>
                      ))}
                    </Select>
                  </td>
                  <td className={cell}>
                    <Badge tone={level}>{formatPercent(pin.confidence)}</Badge>
                  </td>
                  <td className={cell}>
                    <Badge tone="neutral">{PIN_SOURCE_LABELS[pin.source] ?? pin.source}</Badge>
                  </td>
                  <td className={cn(cell, "text-right")}>
                    <button
                      type="button"
                      onClick={(e) => { e.stopPropagation(); removeAt(index); }}
                      className="px-1 text-neutral-500 transition-colors hover:text-confidence-low"
                      aria-label={`Remove pin ${pin.number}`}
                    >
                      &#10005;
                    </button>
                  </td>
                </tr>
              );
            })}
            {shown.length === 0 && (
              <tr><td colSpan={8} className="px-3 py-6 text-center text-[13px] text-neutral-500">No pins match.</td></tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
