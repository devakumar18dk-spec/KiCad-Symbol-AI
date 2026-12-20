"use client";

import { useState } from "react";
import { Badge, Card } from "@/components/ui/Card";
import { Button } from "@/components/ui/Button";
import { runSelfCheck, type SelfCheckResult } from "@/lib/selfCheckApi";
import type { SymbolModel } from "@/lib/types";

const TONE = { error: "low", warn: "medium", info: "neutral" } as const;

interface Props {
  projectId: string;
  symbol: SymbolModel;
  onSelectPin?: (pin: string) => void;
}

export function SelfCheckPanel({ projectId, symbol, onSelectPin }: Props) {
  const [result, setResult] = useState<SelfCheckResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function run() {
    setBusy(true);
    setError(null);
    try {
      setResult(await runSelfCheck(projectId, symbol));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card>
      <div className="label-eyebrow mb-2">Self-check</div>
      <p className="mb-3 text-[12px] leading-relaxed text-neutral-400">
        Compares your pins with the datasheet&apos;s pin table (and asks AI for a second opinion when a key is set).
        It only reports &mdash; it never changes your pins.
      </p>
      <Button size="sm" className="w-full" disabled={busy} onClick={run}>
        {busy ? "Checking…" : result ? "Re-run self-check" : "Run self-check"}
      </Button>
      {error && <p className="mt-3 text-[13px] text-confidence-low" role="alert">{error}</p>}
      {result && (
        <div className="mt-4 space-y-2" data-testid="selfcheck-results">
          <p className="font-mono text-[11px] text-neutral-500">
            {result.datasheet_rows} datasheet row(s) read &middot; AI review: {result.ai_ran ? `yes (${result.ai_provider})` : "not run"}
            {result.ai_dropped > 0 && ` · ${result.ai_dropped} unverifiable AI claim(s) ignored`}
          </p>
          {result.notes.map((n, i) => (
            <p key={`n${i}`} className="text-[12px] text-neutral-500">{n}</p>
          ))}
          {result.findings.length === 0 ? (
            <p className="text-[13px] text-ok-400" data-testid="selfcheck-clean">No discrepancies found.</p>
          ) : (
            <ul className="space-y-1.5">
              {result.findings.map((f, i) => (
                <li key={i} className="rounded-md border border-ink-600 px-3 py-2 text-[13px] leading-relaxed text-neutral-300" data-testid="selfcheck-finding">
                  <div className="mb-1 flex items-center gap-1.5">
                    <Badge tone={TONE[f.severity]}>{f.severity}</Badge>
                    {f.source === "ai" && <Badge tone="accent">AI</Badge>}
                    {f.pin && onSelectPin && (
                      <button className="font-mono text-[11px] text-accent-400 hover:underline" onClick={() => onSelectPin(f.pin!)}>
                        pin {f.pin}
                      </button>
                    )}
                  </div>
                  {f.message}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </Card>
  );
}
