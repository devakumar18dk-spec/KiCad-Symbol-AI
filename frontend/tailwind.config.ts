import type { Config } from "tailwindcss";

// Every colour is a CSS variable (see app/globals.css) so one set of components serves both themes.
const v = (name: string) => `rgb(var(--${name}) / <alpha-value>)`;
const scale = (prefix: string, steps: number[]) => Object.fromEntries(steps.map((s) => [s, v(`${prefix}-${s}`)]));

const config: Config = {
  content: ["./app/**/*.{ts,tsx}", "./components/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        // surfaces: 950 = inset wells and inputs, 900 = page, 800 = panels, 700 = borders, 600 = strong borders
        ink: scale("ink", [600, 700, 800, 900, 950]),
        // text: 50 strongest ... 600 faintest
        neutral: scale("n", [50, 100, 200, 300, 400, 500, 600]),
        // copper: actions, selection, focus, links
        accent: scale("accent", [300, 400, 500, 600, 700]),
        // teal: verified / success
        ok: scale("ok", [300, 400, 500, 600]),
        // ENIG gold: pads, pin numbers, brand mark
        gold: scale("gold", [300, 400, 500]),
        confidence: { high: v("c-high"), medium: v("c-mid"), low: v("c-low") },
        "on-accent": v("on-accent"),
      },
      fontFamily: {
        sans: ["var(--font-plex-sans)", "system-ui", "sans-serif"],
        mono: ["var(--font-plex-mono)", "ui-monospace", "monospace"],
      },
      borderRadius: { DEFAULT: "3px", sm: "2px", md: "5px", lg: "10px" },
      backgroundImage: {
        grid: "linear-gradient(to right, var(--grid-line) 1px, transparent 1px), linear-gradient(to bottom, var(--grid-line) 1px, transparent 1px)",
        "accent-glow": "radial-gradient(circle at 50% 0%, rgb(var(--accent-500) / 0.16), transparent 60%)",
      },
      backgroundSize: { grid: "24px 24px" },
      boxShadow: {
        accent: "0 0 0 1px rgb(var(--accent-500) / 0.3), 0 8px 22px -8px rgb(var(--accent-500) / 0.45)",
        "accent-lg": "0 0 0 1px rgb(var(--accent-500) / 0.4), 0 14px 34px -10px rgb(var(--accent-500) / 0.55)",
      },
    },
  },
  plugins: [],
};

export default config;
