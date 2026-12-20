"use client";

import { useTheme } from "@/lib/theme";

/** Sun/moon switch. Light is the default; the choice is remembered in this browser. */
export function ThemeToggle() {
  const [theme, setTheme] = useTheme();
  const next = theme === "light" ? "dark" : "light";
  return (
    <button
      type="button" onClick={() => setTheme(next)} data-testid="theme-toggle"
      aria-label={`Switch to ${next} theme`} title={`Switch to ${next} theme`}
      className="flex h-8 w-8 items-center justify-center rounded-md border border-ink-700 bg-ink-800 text-neutral-300 transition-colors hover:border-accent-500/60 hover:text-accent-400"
    >
      {theme === "light" ? (
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round"><path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z" /></svg>
      ) : (
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round"><circle cx="12" cy="12" r="4" /><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" /></svg>
      )}
    </button>
  );
}
