"use client";

import { useCallback, useEffect, useState } from "react";
import { Card, Badge } from "@/components/ui/Card";
import { Button } from "@/components/ui/Button";
import { Input } from "@/components/ui/Input";
import { getAuthStatus, getReview, listTeams, reviewAction, setPartTeam, subscribeLive, STATE_LABEL, type ReviewView, type TeamRole } from "@/lib/authApi";

const TONE = { draft: "neutral", in_review: "medium", approved: "accent", published: "high" } as const;

/** Team, review and publish controls for one part. Renders nothing when accounts are off. */
export function ReviewPanel({ projectId, onChanged }: { projectId: string; onChanged?: () => void }) {
  const [enabled, setEnabled] = useState(false);
  const [view, setView] = useState<ReviewView | null>(null);
  const [teams, setTeams] = useState<TeamRole[]>([]);
  const [note, setNote] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      setView(await getReview(projectId));
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not load review state.");
    }
  }, [projectId]);

  useEffect(() => {
    getAuthStatus().then(async (s) => {
      setEnabled(s.auth_enabled);
      if (s.auth_enabled) {
        await load();
        setTeams(await listTeams().catch(() => []));
      }
    }).catch(() => setEnabled(false));
  }, [load]);

  // someone else approved/rejected/published this part: refresh instantly instead of polling
  useEffect(() => {
    if (!enabled) return;
    return subscribeLive((ev) => { if (ev.project_id === projectId) { void load(); onChanged?.(); } });
  }, [enabled, projectId, load, onChanged]);

  async function run(fn: () => Promise<ReviewView>) {
    setBusy(true);
    try {
      setView(await fn());
      setError(null);
      setNote("");
      onChanged?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "That did not work.");
    } finally {
      setBusy(false);
    }
  }

  if (!enabled) return null;
  return (
    <Card data-testid="review-panel">
      <div className="mb-2 flex items-center justify-between">
        <div className="label-eyebrow">Team &amp; review</div>
        {view && <Badge tone={TONE[view.state]} data-testid="review-state">{STATE_LABEL[view.state]}</Badge>}
      </div>
      {error && <p className="mb-2 text-sm text-confidence-low" role="alert">{error}</p>}
      {view && (
        <div className="space-y-3 text-sm text-neutral-300">
          {view.state === "draft" && view.your_role === "owner" && (
            <label className="block text-[13px]">Team
              <select
                aria-label="Team for this part"
                className="mt-1 w-full rounded-md border border-ink-600 bg-ink-900/80 px-3 py-2 text-sm text-neutral-100"
                value={view.team_id ?? ""}
                disabled={busy}
                onChange={(e) => void run(() => setPartTeam(projectId, e.target.value || null))}
              >
                <option value="">Private (only me)</option>
                {teams.filter((t) => t.role !== "viewer").map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
              </select>
            </label>
          )}
          {view.team_name && <p className="text-[13px] text-neutral-400">Team: {view.team_name} &middot; your role: {view.your_role}</p>}
          {view.note && <p className="rounded-md border border-ink-600 bg-ink-800/60 px-3 py-2 text-[13px]">Reviewer note: {view.note}</p>}
          {view.state === "draft" && (
            <Button size="sm" disabled={busy || !view.can.submit || !view.team_id} onClick={() => void run(() => reviewAction(projectId, "submit"))}>Submit for review</Button>
          )}
          {view.state === "draft" && !view.team_id && <p className="text-[12px] text-neutral-500">Choose a team to submit this part for review.</p>}
          {view.state === "in_review" && (
            <>
              <p className="text-[13px] text-neutral-400">Waiting for a reviewer. The part is locked until it is approved or sent back.</p>
              {view.can.review && (
                <div className="space-y-2">
                  <Input aria-label="Review note" placeholder="Note (required when sending back)" value={note} onChange={(e) => setNote(e.target.value)} maxLength={500} />
                  <div className="flex gap-2">
                    <Button size="sm" disabled={busy} onClick={() => void run(() => reviewAction(projectId, "approve", note))}>Approve</Button>
                    <Button size="sm" variant="danger" disabled={busy || !note.trim()} onClick={() => void run(() => reviewAction(projectId, "reject", note))}>Send back</Button>
                  </div>
                </div>
              )}
              <Button size="sm" variant="ghost" disabled={busy} onClick={() => void run(() => reviewAction(projectId, "withdraw"))}>Withdraw</Button>
            </>
          )}
          {view.state === "approved" && (
            <>
              <p className="text-[13px] text-neutral-400">Approved{view.approved_content_current ? "" : " (but the part changed since — publishing will send it back)"}.</p>
              {view.can.publish && <Button size="sm" disabled={busy} onClick={() => void run(() => reviewAction(projectId, "publish"))}>Publish to the shared library</Button>}
            </>
          )}
          {view.state === "published" && (
            <>
              <p className="text-[13px] text-neutral-400">Visible to everyone who signs in.</p>
              {view.your_role === "owner" && <Button size="sm" variant="danger" disabled={busy} onClick={() => void run(() => reviewAction(projectId, "unpublish"))}>Take back to draft</Button>}
            </>
          )}
        </div>
      )}
    </Card>
  );
}
