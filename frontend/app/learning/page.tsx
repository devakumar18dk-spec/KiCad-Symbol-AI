"use client";

import { useCallback, useEffect, useState } from "react";
import { AppHeader } from "@/components/AppHeader";
import { Card } from "@/components/ui/Card";
import { exportUrl, forgetLearning, getLearningSummary, pct, type LearningSummary } from "@/lib/learningApi";

function Stat({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <Card>
      <div className="label-eyebrow mb-1">{label}</div>
      <div className="font-mono text-3xl font-semibold text-neutral-50" data-stat={label}>{value}</div>
      {hint && <div className="mt-1 text-[12px] text-neutral-500">{hint}</div>}
    </Card>
  );
}

export default function LearningPage() {
  const [data, setData] = useState<LearningSummary | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setData(await getLearningSummary());
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not load.");
    }
  }, []);
  useEffect(() => { void load(); }, [load]);

  async function forget() {
    if (!window.confirm("Delete all recorded corrections and accuracy history? The AI will stop receiving lessons learned from them. This cannot be undone.")) return;
    try {
      const n = await forgetLearning();
      setNotice(`Deleted ${n} correction${n === 1 ? "" : "s"}.`);
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not delete.");
    }
  }

  return (
    <>
      <AppHeader compact />
      <main className="mx-auto max-w-5xl px-6 py-10">
        <header className="mb-8">
          <div className="label-eyebrow mb-1">Learning</div>
          <h1 className="text-2xl font-semibold text-neutral-50">How accurate is the AI, and what has it learned from you?</h1>
          <p className="mt-1 text-sm text-neutral-400">
            Every time you save a part in the editor, your changes are compared with what the AI first produced. Names and pin types you fixed are remembered; patterns seen in at least two different parts are added as hints to future extractions.
            The image always stays the source of truth.
          </p>
        </header>

        {error && <p className="mb-4 text-sm text-confidence-low" role="alert">{error}</p>}
        {notice && <p className="mb-4 text-sm text-ok-300" role="status">{notice}</p>}
        {!data && !error && <p className="text-sm text-neutral-400">Loading…</p>}

        {data && data.projects_reviewed === 0 && (
          <Card className="text-sm text-neutral-400">Nothing yet. Extract a part with AI, check it in the editor and press Save: that is what starts the measurement.</Card>
        )}

        {data && data.projects_reviewed > 0 && (
          <>
            <div className="mb-6 grid grid-cols-2 gap-4 md:grid-cols-4">
              <Stat label="Pins right first time" value={pct(data.accuracy)} hint={`${data.pins_correct} of ${data.pins_checked} pins in ${data.projects_reviewed} part${data.projects_reviewed === 1 ? "" : "s"}`} />
              <Stat label="Names correct" value={pct(data.name_accuracy)} />
              <Stat label="Types correct" value={pct(data.type_accuracy)} />
              <Stat label="Missed / invented" value={`${data.missed_pins} / ${data.extra_pins}`} hint="pins you added / removed" />
            </div>

            <div className="mb-6 grid gap-4 md:grid-cols-2">
              <Card>
                <div className="label-eyebrow mb-3">By AI provider</div>
                <table className="w-full text-left text-[13px]">
                  <thead className="text-neutral-500"><tr><th className="py-1 font-medium">Provider</th><th className="font-medium">Parts</th><th className="font-medium">Pins</th><th className="font-medium">Right</th></tr></thead>
                  <tbody>
                    {data.by_provider.map((p) => (
                      <tr key={p.provider} className="border-t border-ink-700"><td className="py-1.5 font-mono">{p.provider}</td><td>{p.projects}</td><td>{p.pins}</td><td>{pct(p.accuracy)}</td></tr>
                    ))}
                  </tbody>
                </table>
              </Card>
              <Card>
                <div className="label-eyebrow mb-3">Do the hints help?</div>
                <p className="text-[13px] text-neutral-300">With hints: <span className="font-mono">{pct(data.with_hints.accuracy)}</span> <span className="text-neutral-500">({data.with_hints.projects} parts)</span></p>
                <p className="mt-1 text-[13px] text-neutral-300">Without hints: <span className="font-mono">{pct(data.without_hints.accuracy)}</span> <span className="text-neutral-500">({data.without_hints.projects} parts)</span></p>
                <p className="mt-3 text-[12px] text-neutral-500">Small samples are noisy: treat this as a trend, not proof.{!data.hints_enabled && " Hints are currently OFF (LEARNING_HINTS=false)."}</p>
              </Card>
            </div>
          </>
        )}

        {data && (
          <Card className="mb-6">
            <div className="label-eyebrow mb-3">Lessons the AI is told</div>
            {data.lessons.length === 0 ? (
              <p className="text-sm text-neutral-400">None yet. A lesson needs the same fix in at least two different parts.</p>
            ) : (
              <ul className="space-y-1.5 text-[13px] text-neutral-200" aria-label="Lessons">
                {data.lessons.map((l, i) => <li key={i}>&bull; {l}</li>)}
              </ul>
            )}
          </Card>
        )}

        <Card>
          <div className="label-eyebrow mb-3">Your data</div>
          <div className="flex flex-wrap items-center gap-3">
            <a href={exportUrl("jsonl")} download className="rounded-md border border-accent-500/40 px-3 py-1.5 font-mono text-[12px] text-accent-300 hover:bg-accent-500/10">Export dataset (.jsonl)</a>
            <a href={exportUrl("csv")} download className="rounded-md border border-ink-600 px-3 py-1.5 font-mono text-[12px] text-neutral-300 hover:text-accent-300">Export (.csv)</a>
            <button type="button" onClick={forget} className="rounded-md border border-ink-600 px-3 py-1.5 font-mono text-[12px] text-neutral-400 hover:text-confidence-low">Forget everything</button>
          </div>
          <p className="mt-3 text-[12px] text-neutral-500">Everything stays in your own database. Deleting a part also deletes its corrections.</p>
        </Card>
      </main>
    </>
  );
}
