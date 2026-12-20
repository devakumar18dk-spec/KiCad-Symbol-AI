"use client";

import { useState } from "react";
import { FootprintPreview } from "@/components/FootprintPanel";
import { generateFootprint, type FootprintResult } from "@/lib/footprintApi";
import { autoFootprint, type AutoFootprint, type PackageCandidate } from "@/lib/packageApi";
import { Card } from "@/components/ui/Card";
import { Button } from "@/components/ui/Button";

/** The headline feature: read the datasheet, choose the package when the evidence settles it, generate and save the footprint. */
export function AutoFootprintPanel({ projectId, onApplied }: { projectId: string; onApplied: (footprintName: string) => void }) {
  const [auto, setAuto] = useState<AutoFootprint | null>(null);
  const [autoBusy, setAutoBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [preview, setPreview] = useState<FootprintResult | null>(null);

  async function runAuto(index?: number) {
    setAutoBusy(true);
    setError(null);
    try {
      const result = await autoFootprint(projectId, index);
      setAuto(result);
      if (result.applied && result.footprint_name) {
        onApplied(result.footprint_name);
        const chosen = result.selected !== null ? result.candidates[result.selected] : null;
        setPreview(chosen ? await generateFootprint(chosen.spec).catch(() => null) : null);
      } else {
        setPreview(null);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not generate the footprint.");
    } finally {
      setAutoBusy(false);
    }
  }

  return (
    <Card bracketed>
      <div data-testid="auto-footprint">
        <div className="mb-1 font-mono text-[13px] font-semibold text-neutral-100">Footprint from the datasheet</div>
        <p className="mb-3 text-[12px] leading-relaxed text-neutral-400">
          Reads the package name, pitch and outline table from the datasheet text, builds an IPC-7351B land pattern and saves it with this part. Works without an AI key.
        </p>
        <Button className="w-full" disabled={autoBusy} onClick={() => void runAuto()}>
          {autoBusy ? "Reading the datasheet…" : "Auto-generate footprint from datasheet"}
        </Button>
        {error && <p className="mt-2 text-[12px] text-confidence-low" role="alert">{error}</p>}

        {auto && (
          <div className="mt-2 space-y-2 text-[12px] text-neutral-300">
            {auto.applied && auto.selected !== null ? (
              <p className="text-ok-300" data-testid="auto-applied">
                &#10003; Footprint <span className="font-mono">{auto.footprint_name}</span> generated and saved
                {auto.candidates[auto.selected]?.confidence ? <> ({auto.candidates[auto.selected].confidence} confidence)</> : null}.
              </p>
            ) : (
              <p className="text-confidence-medium" data-testid="auto-needs-choice">
                &#9888; The datasheet does not settle it yet{auto.candidates.length ? ": pick the package that matches the drawing." : "."}
              </p>
            )}
            {auto.reasons.map((r, i) => <p key={i} className="text-neutral-500">{r}</p>)}
            {auto.footprint_warnings?.map((w, i) => <p key={"w" + i} className="text-confidence-medium">&#9888; {w}</p>)}
            {preview && <FootprintPreview fp={preview} className="h-52" />}
            {auto.candidates.map((c: PackageCandidate, i) => (
              <div key={c.label + i} className={`rounded-md border p-2.5 ${auto.applied && auto.selected === i ? "border-accent-500/60" : "border-ink-600"} bg-ink-800/50`} data-testid="auto-candidate">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-mono text-[13px] text-neutral-100">{c.label} <span className="text-neutral-500">· {c.confidence ?? "low"}</span></span>
                  {!(auto.applied && auto.selected === i) && <Button size="sm" variant="secondary" disabled={autoBusy} onClick={() => void runAuto(i)}>Use this</Button>}
                </div>
                <ul className="mt-1.5 space-y-0.5">
                  {Object.entries(c.evidence).filter(([, q]) => q).map(([k, q]) => (
                    <li key={k}><span className="text-neutral-500">{k.replace(/_/g, " ")}</span> &ldquo;{q}&rdquo; <span className="text-neutral-500">({c.sources[k]})</span></li>
                  ))}
                  {(c.checks ?? []).map((k, j) => (
                    <li key={"c" + j} className={k.ok === false ? "text-confidence-low" : k.ok ? "text-ok-300/80" : "text-neutral-500"}>
                      {k.ok === false ? "✗" : k.ok ? "✓" : "•"} {k.name}: {k.detail}
                    </li>
                  ))}
                  {c.notes.map((n, j) => <li key={"n" + j} className="text-confidence-medium">&#9888; {n}</li>)}
                </ul>
              </div>
            ))}
            <p className="text-[11px] text-neutral-500">Values come from the datasheet text (quoted above). Check them against the drawing before ordering boards.</p>
          </div>
        )}
      
      </div>
    </Card>
  );
}
