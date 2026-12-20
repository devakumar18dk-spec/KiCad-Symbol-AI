"use client";

import { useRef, useState } from "react";
import { AppHeader } from "@/components/AppHeader";
import { LintReport } from "@/components/LintReport";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { auditFiles, type AuditResult } from "@/lib/auditApi";

export default function AuditPage() {
  const input = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<AuditResult | null>(null);

  async function run(files: File[]) {
    if (files.length === 0) return;
    setBusy(true); setError(null);
    try { setResult(await auditFiles(files)); }
    catch (e) { setResult(null); setError(e instanceof Error ? e.message : "Audit failed"); }
    finally { setBusy(false); }
  }

  return (
    <>
      <AppHeader />
      <main className="mx-auto max-w-4xl space-y-4 px-4 py-6">
        <div>
          <h1 className="text-xl font-semibold text-neutral-100">Library audit</h1>
          <p className="mt-1 max-w-2xl text-[13px] text-neutral-400">
            Drop any KiCad <span className="font-mono">.kicad_sym</span>, <span className="font-mono">.kicad_mod</span> or a
            <span className="font-mono"> .zip</span> of them (for example a zipped <span className="font-mono">.pretty</span> folder). Files are read in
            memory and not stored. Checks a subset of the KiCad Library Convention (KiCad 6+ files only).
          </p>
        </div>
        <Card
          className="border-dashed text-center"
          onDragOver={(e) => e.preventDefault()}
          onDrop={(e) => { e.preventDefault(); run(Array.from(e.dataTransfer.files)); }}
          data-testid="audit-drop"
        >
          <input ref={input} type="file" multiple accept=".kicad_mod,.kicad_sym,.zip" className="sr-only" data-testid="audit-input"
            onChange={(e) => { run(Array.from(e.target.files ?? [])); e.target.value = ""; }} />
          <Button onClick={() => input.current?.click()} disabled={busy}>{busy ? "Checking…" : "Choose library files"}</Button>
          <p className="mt-2 text-[12px] text-neutral-500">or drop them here</p>
        </Card>
        {error && <Card className="border-confidence-low/40 text-sm text-confidence-low" data-testid="audit-error">{error}</Card>}
        {result && <Card><LintReport result={result} /></Card>}
      </main>
    </>
  );
}
