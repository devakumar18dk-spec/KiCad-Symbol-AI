import { ApiError } from "@/lib/api";
import type { Pin } from "@/lib/types";

export type SplitStrategy = "gates" | "power" | "chunks" | "none";

export interface SplitSuggestion {
  strategy: SplitStrategy;
  assignments: Record<string, number>;
  unit_count: number;
  changed: boolean;
  note: string;
}

/** Asks the server how to split the pins into units. Pure suggestion: nothing is saved. */
export async function suggestSplit(pins: Pin[], strategy: SplitStrategy, maxPins = 32): Promise<SplitSuggestion> {
  const response = await fetch("/api/units/suggest", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ pins: pins.map((p) => ({ number: p.number, name: p.name, type: p.type })), strategy, max_pins: maxPins }),
  });
  if (!response.ok) {
    let detail = `Request failed (${response.status})`;
    try {
      const body = await response.json();
      if (typeof body?.detail === "string") detail = body.detail;
    } catch { /* keep default */ }
    throw new ApiError(response.status, detail);
  }
  return response.json();
}

/** Applies a suggestion to the pins (returns new pins; pin values other than `unit` are untouched). */
export function applySplit(pins: Pin[], assignments: Record<string, number>): Pin[] {
  return pins.map((p) => ({ ...p, unit: assignments[p.number] ?? p.unit ?? 1 }));
}
