"use client";

import { useEffect, useRef, useState } from "react";
import { AppHeader } from "@/components/AppHeader";
import { CalculatorCard } from "@/components/CalculatorCard";
import { NeuralTree, type TreeCat } from "@/components/NeuralTree";
import { fetchCalculators, type CalcCatalog } from "@/lib/calculatorsApi";
import { cn } from "@/lib/utils";

// Each category gets its own toy colour; "All" is copper.
const HUES = ["var(--toy-sky)", "var(--toy-violet)", "var(--toy-teal)", "var(--toy-copper)"];
const HEX = [0x1e78dc, 0x7050dc, 0x0a8c7c, 0xd6541c];

export default function CalculatorsPage() {
  const [cat, setCat] = useState<CalcCatalog | null>(null);
  const [tab, setTab] = useState<string>("all");
  const [error, setError] = useState<string | null>(null);
  const [flash, setFlash] = useState<string | null>(null);
  const flashTimer = useRef<number>();

  useEffect(() => {
    fetchCalculators().then(setCat).catch(() => setError("Could not load the calculators (is the backend running, and are you signed in?)."));
  }, []);

  const keys = cat ? Object.keys(cat.categories) : [];
  const hueOf = (key: string) => (key === "all" ? "var(--toy-copper)" : HUES[keys.indexOf(key) % HUES.length]);
  const tabs: [string, string][] = cat ? [["all", "All"], ...Object.entries(cat.categories)] : [];
  const shown = cat ? cat.calculators.filter((c) => tab === "all" || c.category === tab) : [];

  const tree: TreeCat[] = cat
    ? tabs.map(([key, label]) => ({
        key,
        label: `${label} · ${key === "all" ? cat.calculators.length : cat.calculators.filter((c) => c.category === key).length}`,
        hue: hueOf(key),
        leaves: cat.calculators.filter((c) => key === "all" || c.category === key).map((c) => ({ id: c.id, title: c.title, cat: c.category, hue: hueOf(c.category) })),
      }))
    : [];

  function jump(id: string, catKey: string) {
    setTab((t) => (t === "all" || t === catKey ? t : catKey));
    window.setTimeout(() => {
      document.getElementById(`calc-card-${id}`)?.scrollIntoView({ behavior: "smooth", block: "center" });
      setFlash(id);
      window.clearTimeout(flashTimer.current);
      flashTimer.current = window.setTimeout(() => setFlash(null), 1500);
    }, 90);
  }

  return (
    <>
      <AppHeader compact />
      <main className="relative mx-auto max-w-[1480px] overflow-hidden px-6 pb-14 pt-8">
        {/* floating glossy bubbles */}
        {[
          ["6%", "18%", 64, "var(--toy-sky)", "0s"], ["92%", "10%", 48, "var(--toy-violet)", "-3s"], ["88%", "46%", 78, "var(--toy-teal)", "-5s"], ["3%", "62%", 54, "var(--toy-copper)", "-2s"],
        ].map(([l, t, s, h, d], i) => (
          <span key={i} aria-hidden className="toy-bubble hidden xl:block" style={{ left: l as string, top: t as string, width: s as number, height: s as number, ["--h" as string]: h as string, animationDelay: d as string }} />
        ))}

        <div className="relative -mx-4 -mt-3 max-w-3xl rounded-2xl bg-ink-900/80 px-4 pb-3 pt-3 backdrop-blur-[3px]">
          <h1 className="text-4xl font-bold tracking-tight text-neutral-50 sm:text-5xl">Design calculators</h1>
          <p className="mt-2 max-w-2xl text-[15px] leading-relaxed text-neutral-400">
            Impedance, trace current, decoupling, UART timing, paste and mask rules. Pick a branch, or tap any leaf to jump to its calculator.
            Each card shows its formula. Results are approximations (IPC-2141 / IPC-2221 style): confirm critical values with your fabricator&apos;s stackup.
          </p>
        </div>

        {error && <p role="alert" className="mt-6 text-confidence-low">{error}</p>}

        {cat && (
          <>
            <div className="relative mt-4 hidden lg:block"><NeuralTree cats={tree} active={tab} onSelect={setTab} onJump={jump} /></div>
            {/* narrow screens: plain pills instead of the tree */}
            <div className="mt-6 flex flex-wrap gap-2 lg:hidden" role="tablist" aria-label="Calculator categories">
              {tabs.map(([key, label]) => (
                <button key={key} role="tab" aria-selected={tab === key} onClick={() => setTab(key)}
                  className={cn("rounded-full border-2 px-4 py-1.5 text-[13px] font-bold transition-transform active:scale-95", tab === key ? "text-white" : "border-ink-600 text-neutral-400")}
                  style={tab === key ? { background: `rgb(${hueOf(key)})`, borderColor: `color-mix(in srgb, rgb(${hueOf(key)}) 55%, black)` } : undefined}>{label}</button>
              ))}
            </div>
          </>
        )}

        <div className="relative mt-10 grid gap-x-8 gap-y-9 px-3 md:grid-cols-2 xl:grid-cols-3">
          {shown.map((c) => <CalculatorCard key={c.id} calc={c} hue={hueOf(c.category)} hueHex={HEX[keys.indexOf(c.category) % HEX.length]} flash={flash === c.id} />)}
        </div>
      </main>
    </>
  );
}
