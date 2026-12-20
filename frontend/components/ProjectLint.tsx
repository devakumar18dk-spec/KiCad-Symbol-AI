"use client";

import { useState } from "react";
import { LintReport } from "@/components/LintReport";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { lintProject, type AuditResult } from "@/lib/auditApi";

/** On-demand library check of the symbol + footprint this part would export. `revision` clears a stale result. */
export function ProjectLint({ projectId, revision }: { projectId: string; revision: number }) {
  const [state, setState] = useState<{ rev: number; result: AuditResult } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function run() {
    setBusy(true); setError(null);
    try { setState({ rev: revision, result: await lintProject(projectId) }); }
    catch (e) { setState(null); setError(e instanceof Error ? e.message : "Check failed"); }
    finally { setBusy(false); }
  }
  const fresh = state && state.rev === revision ? state.result : null;

  return (
    <Card data-testid="project-lint">
      <div className="mb-1 text-[13px] font-semibold text-neutral-200">Library check</div>
      <p className="mb-3 text-[12px] text-neutral-400">
        Checks the exported symbol and footprint against a subset of the KiCad Library Convention (grid, pin lengths, layers, courtyard, naming).
      </p>
      <Button size="sm" onClick={run} disabled={busy} data-testid="run-lint">{busy ? "Checking…" : fresh ? "Check again" : "Run library check"}</Button>
      {state && !fresh && <p className="mt-2 text-[12px] text-gold-400">The part changed since this check. Run it again.</p>}
      {error && <p className="mt-2 text-[12px] text-confidence-low" data-testid="lint-error">{error}</p>}
      {fresh && <div className="mt-3"><LintReport result={fresh} /></div>}
    </Card>
  );
}
