"use client";

import { useEffect, useState } from "react";

export type Theme = "light" | "dark";
export const THEME_KEY = "kicad-symbol-ai-theme";

/** Runs before first paint (see layout.tsx) so there is no flash of the wrong theme. Light is the default. */
export const THEME_INIT_SCRIPT = `try{var t=localStorage.getItem("${THEME_KEY}");document.documentElement.dataset.theme=(t==="dark"||t==="light")?t:"light"}catch(e){document.documentElement.dataset.theme="light"}`;

export function currentTheme(): Theme {
  return typeof document !== "undefined" && document.documentElement.dataset.theme === "dark" ? "dark" : "light";
}

export function setTheme(t: Theme) {
  document.documentElement.dataset.theme = t;
  try { localStorage.setItem(THEME_KEY, t); } catch { /* private mode: the choice just isn't remembered */ }
}

export function useTheme(): [Theme, (t: Theme) => void] {
  const [theme, set] = useState<Theme>("light");
  useEffect(() => {
    set(currentTheme());
    const mo = new MutationObserver(() => set(currentTheme()));
    mo.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    return () => mo.disconnect();
  }, []);
  return [theme, (t) => { setTheme(t); set(t); }];
}

export interface CanvasColors {
  bg: string; dot: string; body: string; bodyLine: string; ref: string; value: string;
  pinNo: string; pinName: string; sel: string; high: string; mid: string; low: string;
}

const FALLBACK: CanvasColors = {
  bg: "#F5F7F9", dot: "#C9D1DA", body: "#FFF4CF", bodyLine: "#8A5A00", ref: "#0E7A6F", value: "#566170",
  pinNo: "#8A6410", pinName: "#151A21", sel: "#C9501B", high: "#0F8A7E", mid: "#B07A12", low: "#CE3C34",
};

/** Konva paints on a canvas and cannot read CSS variables, so resolve them to hex (and re-resolve when the theme flips). */
export function useCanvasColors(): CanvasColors {
  const [theme] = useTheme();
  const [colors, setColors] = useState<CanvasColors>(FALLBACK);
  useEffect(() => {
    const cs = getComputedStyle(document.documentElement);
    const get = (n: string, d: string) => cs.getPropertyValue(`--cv-${n}`).trim() || d;
    setColors({
      bg: get("bg", FALLBACK.bg), dot: get("dot", FALLBACK.dot), body: get("body", FALLBACK.body), bodyLine: get("body-line", FALLBACK.bodyLine),
      ref: get("ref", FALLBACK.ref), value: get("value", FALLBACK.value), pinNo: get("pin-no", FALLBACK.pinNo), pinName: get("pin-name", FALLBACK.pinName),
      sel: get("sel", FALLBACK.sel), high: get("high", FALLBACK.high), mid: get("mid", FALLBACK.mid), low: get("low", FALLBACK.low),
    });
  }, [theme]);
  return colors;
}
