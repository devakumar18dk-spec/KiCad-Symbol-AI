import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

export function confidenceLevel(confidence: number): "high" | "medium" | "low" {
  if (confidence >= 0.75) return "high";
  if (confidence >= 0.5) return "medium";
  return "low";
}

export function confidenceHex(confidence: number, colors: { high: string; mid: string; low: string } = { high: "#0F8A7E", mid: "#B07A12", low: "#CE3C34" }): string {
  const level = confidenceLevel(confidence);
  return { high: colors.high, medium: colors.mid, low: colors.low }[level];
}

export function formatPercent(confidence: number): string {
  return `${Math.round(confidence * 100)}%`;
}

export const PIN_TYPE_LABELS: Record<string, string> = {
  input: "Input", output: "Output", bidirectional: "Bidirectional", tri_state: "Tri-state",
  passive: "Passive", power_input: "Power in", power_output: "Power out",
  open_collector: "Open collector", open_emitter: "Open emitter",
  not_connected: "No connect", unspecified: "Unspecified",
};

export const PIN_SOURCE_LABELS: Record<string, string> = {
  vision: "AI vision", ocr: "OCR", merged: "AI + OCR", pdf: "Datasheet text", manual: "Manual",
};

export const PROVIDER_LABELS: Record<string, string> = {
  openai: "OpenAI", anthropic: "Anthropic Claude", google: "Google Gemini",
};
