"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { ThemeToggle } from "@/components/ThemeToggle";
import { cn } from "@/lib/utils";
import { useEffect, useState } from "react";
import { listProviders } from "@/lib/api";
import { getAuthStatus, getMe, logout, type Me } from "@/lib/authApi";

/** A small chip/IC glyph, drawn directly rather than pulled from an icon
 * pack -- four leads on a body reads instantly as "electronics" without
 * needing a real logo asset. */
function ChipMark() {
  return (
    <svg width="22" height="22" viewBox="0 0 24 24" fill="none" aria-hidden>
      <rect x="6" y="6" width="12" height="12" rx="1.5" stroke="rgb(var(--gold-400))" strokeWidth="1.6" />
      <circle cx="9" cy="9" r="1" fill="rgb(var(--gold-400))" />
      {[4, 8, 12, 16, 20].map((y) => (
        <line key={`l-${y}`} x1="0" y1={y} x2="6" y2={y} stroke="rgb(var(--gold-400))" strokeWidth="1.6" opacity={y === 4 || y === 20 ? 0.35 : 1} />
      ))}
      {[4, 8, 12, 16, 20].map((y) => (
        <line key={`r-${y}`} x1="18" y1={y} x2="24" y2={y} stroke="rgb(var(--gold-400))" strokeWidth="1.6" opacity={y === 4 || y === 20 ? 0.35 : 1} />
      ))}
    </svg>
  );
}

export function AppHeader({ compact = false }: { compact?: boolean }) {
  const [ready, setReady] = useState<boolean | null>(null);
  const [authOn, setAuthOn] = useState(false);
  const [me, setMe] = useState<Me | null>(null);

  useEffect(() => {
    getAuthStatus().then(async (s) => {
      setAuthOn(s.auth_enabled);
      if (s.auth_enabled) setMe(await getMe().catch(() => null));
    }).catch(() => undefined);
  }, []);

  useEffect(() => {
    listProviders()
      .then((providers) => setReady(providers.some((p) => p.configured)))
      .catch(() => setReady(false));
  }, []);

  const path = usePathname();
  const links: { href: string; label: string; show?: boolean }[] = [
    { href: "/library", label: "Library" },
    { href: "/footprints", label: "Footprints" },
    { href: "/audit", label: "Audit" },
    { href: "/calculators", label: "Calculators" },
    { href: "/batch", label: "Batch" },
    { href: "/learning", label: "Learning" },
    { href: "/team", label: "Team", show: authOn },
  ];
  const linkClass = (active: boolean) =>
    cn("relative px-1 py-1 text-[13px] font-medium transition-colors", active ? "text-neutral-50 after:absolute after:inset-x-0 after:-bottom-[13px] after:h-0.5 after:bg-accent-500" : "text-neutral-400 hover:text-accent-400");

  return (
    <header className="sticky top-0 z-20 border-b border-ink-700 bg-ink-800/90 backdrop-blur-md">
      <div className={`mx-auto flex items-center justify-between gap-4 ${compact ? "max-w-none px-4 py-2.5" : "max-w-[1480px] px-8 py-3"}`}>
        <Link href="/" className="group flex items-center gap-2.5">
          <ChipMark />
          <span className="font-mono text-[14px] font-semibold tracking-tight text-neutral-50 transition-colors group-hover:text-accent-400">
            KiCad Symbol <span className="text-gold-400">AI</span>
          </span>
        </Link>

        <nav className="flex items-center gap-5">
          {links.filter((l) => l.show !== false).map((l) => (
            <Link key={l.href} href={l.href} className={linkClass(path?.startsWith(l.href) ?? false)}>{l.label}</Link>
          ))}
          <a href="/api/plugin/download" download="kicad-symbol-ai-plugin.zip" className={linkClass(false)}>KiCad plugin</a>
        </nav>

        <div className="flex items-center gap-3">
          {authOn && (
            <div className="flex items-center gap-3 text-[12px] text-neutral-400" data-testid="user-chip">
              {me ? (
                <>
                  <span>{me.name}</span>
                  <button type="button" className="hover:text-accent-400" onClick={() => { void logout().finally(() => { window.location.href = "/login"; }); }}>Sign out</button>
                </>
              ) : (
                <Link href="/login" className="hover:text-accent-400">Sign in</Link>
              )}
            </div>
          )}
          <div className="flex items-center gap-2 rounded-full border border-ink-700 bg-ink-900/60 px-2.5 py-1 text-[12px] text-neutral-400" title={ready ? "An AI vision provider is configured" : "No AI key in backend/.env. Sample part and footprint generation still work without one."}>
            <span className={`h-1.5 w-1.5 rounded-full ${ready === null ? "bg-neutral-600" : ready ? "bg-ok-400 shadow-[0_0_8px_2px_rgb(var(--ok-400)/0.55)]" : "bg-confidence-medium"}`} />
            {ready === null ? "Checking…" : ready ? "AI ready" : "No AI key"}
          </div>
          <ThemeToggle />
        </div>
      </div>
    </header>
  );
}
