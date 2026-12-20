"use client";

import { cn } from "@/lib/utils";
import type { AuditResult, LintFinding } from "@/lib/auditApi";

const TONE: Record<string, string> = {
  error: "border-confidence-low/50 bg-confidence-low/10 text-confidence-low",
  warning: "border-gold-500/50 bg-gold-500/10 text-gold-400",
  info: "border-ink-600 bg-ink-800 text-neutral-400",
};

function Row({ f }: { f: LintFinding }) {
  return (
    <li className="flex items-start gap-2 py-1 text-[12px]" data-testid={`finding-${f.id}`}>
      <span className={cn("mt-0.5 shrink-0 rounded border px-1.5 font-mono text-[10px]", TONE[f.severity])}>{f.severity}</span>
      <span className="min-w-0 flex-1 text-neutral-300">
        {f.message}
        {f.where && <span className="text-neutral-500"> (pin/pad {f.where})</span>}
      </span>
      {f.klc && <span className="shrink-0 font-mono text-[10px] text-neutral-500" title="KiCad Library Convention rule">KLC {f.klc}</span>}
    </li>
  );
}

/** Renders a lint/audit result. Says what was and was not checked: a clean report is not a KLC compliance claim. */
export function LintReport({ result }: { result: AuditResult }) {
  const t = result.totals;
  return (
    <div className="space-y-3" data-testid="lint-report">
      <p className="text-[12px] text-neutral-300" data-testid="lint-totals">
        {t.items} item{t.items === 1 ? "" : "s"} checked: <b>{t.clean_items}</b> without errors or warnings, {t.error} error{t.error === 1 ? "" : "s"}, {t.warning} warning{t.warning === 1 ? "" : "s"}
        {t.unreadable > 0 && <>, {t.unreadable} file{t.unreadable === 1 ? "" : "s"} unreadable</>}.
      </p>
      {result.reports.map((r) => (
        <div key={r.name} className="rounded-md border border-ink-700/70 bg-ink-900/40 p-2.5" data-testid="lint-file">
          <div className="font-mono text-[12px] text-neutral-200">{r.name}</div>
          {r.error && <p className="mt-1 text-[12px] text-confidence-low">{r.error}</p>}
          {r.items.map((it) => (
            <div key={it.name} className="mt-1.5">
              <div className="flex items-center gap-2 text-[11px] text-neutral-400">
                <span className="font-mono">{it.name}</span>
                <span className={it.summary.error === 0 && it.summary.warning === 0 ? "text-ok-400" : "text-gold-400"}>
                  {it.summary.error === 0 && it.summary.warning === 0 ? "no errors or warnings" : `${it.summary.error} error, ${it.summary.warning} warning`}
                </span>
              </div>
              <ul className="divide-y divide-ink-700/40">{it.findings.map((f, i) => <Row key={`${f.id}-${f.where}-${i}`} f={f} />)}</ul>
            </div>
          ))}
        </div>
      ))}
      <p className="text-[11px] text-neutral-500">
        Rules covered: footprint {result.covered_rules.footprint.join(", ")}; symbol {result.covered_rules.symbol.join(", ")}.
        A clean result means none of these checks failed, not that the library is KiCad-Library-Convention compliant.
      </p>
    </div>
  );
}
