"use client";

import { FormEvent, useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { AppHeader } from "@/components/AppHeader";
import { Card, Badge } from "@/components/ui/Card";
import { Button } from "@/components/ui/Button";
import { Input } from "@/components/ui/Input";
import {
  createTeam, getAudit, getMe, getMembers, getQueue, listTeams, removeMember, setMember, subscribeLive, ROLES,
  type AuditView, type Me, type Member, type ReviewView, type TeamRole,
} from "@/lib/authApi";

export default function TeamPage() {
  const [me, setMe] = useState<Me | null>(null);
  const [teams, setTeams] = useState<TeamRole[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [members, setMembers] = useState<Member[]>([]);
  const [queue, setQueue] = useState<ReviewView[]>([]);
  const [audit, setAudit] = useState<AuditView | null>(null);
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<string>("editor");
  const [error, setError] = useState<string | null>(null);
  const [live, setLive] = useState<string | null>(null);

  const guard = useCallback(async (fn: () => Promise<void>) => {
    try { await fn(); setError(null); } catch (e) { setError(e instanceof Error ? e.message : "Failed."); }
  }, []);

  const reload = useCallback(() => guard(async () => {
    const m = await getMe();
    setMe(m);
    const t = await listTeams();
    setTeams(t);
    setQueue(await getQueue("in_review"));
    if (m.is_admin) setAudit(await getAudit());
    setSelected((cur) => cur ?? t[0]?.id ?? null);
  }), [guard]);

  useEffect(() => { void reload(); }, [reload]);
  useEffect(() => { if (selected) void guard(async () => setMembers(await getMembers(selected))); }, [selected, guard, teams]);
  useEffect(() => subscribeLive((ev) => { setLive(`${ev.actor} ${ev.action.replace("_", " ")} ${ev.part_number}`); void reload(); }), [reload]);

  const mine = teams.find((t) => t.id === selected);
  const isOwner = mine?.role === "owner" || me?.is_admin;

  return (
    <>
      <AppHeader compact />
      <main className="mx-auto max-w-5xl px-6 py-10">
        <header className="mb-6">
          <div className="label-eyebrow mb-1">Teams</div>
          <h1 className="text-2xl font-semibold text-neutral-50">Shared libraries and review</h1>
          <p className="mt-1 text-sm text-neutral-400">A part moves draft &rarr; in review &rarr; approved &rarr; published. Someone other than the submitter must approve it.</p>
        </header>
        {error && <p className="mb-4 text-sm text-confidence-low" role="alert">{error}</p>}
        {live && <p className="mb-4 text-sm text-accent-300" role="status" data-testid="live-banner">Live: {live}</p>}

        <div className="grid gap-6 md:grid-cols-2">
          <Card>
            <div className="label-eyebrow mb-2">Your teams</div>
            <ul className="mb-3 space-y-1">
              {teams.map((t) => (
                <li key={t.id}>
                  <button type="button" onClick={() => setSelected(t.id)} className={`w-full rounded px-2 py-1.5 text-left text-sm ${t.id === selected ? "bg-ink-700 text-neutral-50" : "text-neutral-300 hover:bg-ink-800"}`}>
                    {t.name} <Badge className="ml-2">{t.role}</Badge>
                  </button>
                </li>
              ))}
              {teams.length === 0 && <li className="text-sm text-neutral-500">You are not in a team yet.</li>}
            </ul>
            <form className="flex gap-2" onSubmit={(e: FormEvent) => { e.preventDefault(); void guard(async () => { const t = await createTeam(name); setName(""); setSelected(t.id); await reload(); }); }}>
              <Input aria-label="New team name" placeholder="New team name" value={name} maxLength={60} onChange={(e) => setName(e.target.value)} />
              <Button type="submit" size="sm" disabled={!name.trim()}>Create</Button>
            </form>
          </Card>

          <Card>
            <div className="label-eyebrow mb-2">Members{mine ? ` of ${mine.name}` : ""}</div>
            <ul className="mb-3 divide-y divide-ink-700/60">
              {members.map((m) => (
                <li key={m.user_id} className="flex items-center justify-between py-1.5 text-sm text-neutral-300">
                  <span>{m.name} <span className="text-neutral-500">{m.email}</span></span>
                  <span className="flex items-center gap-2">
                    <Badge>{m.role}</Badge>
                    {(isOwner || m.user_id === me?.id) && (
                      <button type="button" aria-label={`Remove ${m.email}`} className="text-[12px] text-confidence-low hover:underline"
                        onClick={() => void guard(async () => { await removeMember(selected!, m.user_id); await reload(); setMembers(await getMembers(selected!).catch(() => [])); })}>
                        {m.user_id === me?.id ? "leave" : "remove"}
                      </button>
                    )}
                  </span>
                </li>
              ))}
            </ul>
            {isOwner && selected && (
              <form className="space-y-2" onSubmit={(e: FormEvent) => { e.preventDefault(); void guard(async () => { setMembers(await setMember(selected, email, role)); setEmail(""); }); }}>
                <Input aria-label="Member email" type="email" placeholder="teammate@example.com (must have registered)" value={email} onChange={(e) => setEmail(e.target.value)} required />
                <div className="flex gap-2">
                  <select aria-label="Role" className="rounded-md border border-ink-600 bg-ink-900/80 px-3 py-2 text-sm text-neutral-100" value={role} onChange={(e) => setRole(e.target.value)}>
                    {ROLES.map((r) => <option key={r} value={r}>{r}</option>)}
                  </select>
                  <Button type="submit" size="sm">Add / change role</Button>
                </div>
              </form>
            )}
          </Card>
        </div>

        <Card className="mt-6">
          <div className="label-eyebrow mb-2">Waiting for your review</div>
          {queue.length === 0 ? <p className="text-sm text-neutral-500">Nothing is waiting.</p> : (
            <ul className="space-y-1">
              {queue.map((q) => (
                <li key={q.id} className="text-sm text-neutral-300">
                  <Link href={`/editor?project=${q.id}`} className="text-accent-300 hover:underline">{q.part_number}</Link> <span className="text-neutral-500">in {q.team_name}</span>
                </li>
              ))}
            </ul>
          )}
        </Card>

        {audit && (
          <Card className="mt-6" data-testid="audit-card">
            <div className="mb-2 flex items-center justify-between">
              <div className="label-eyebrow">Audit log</div>
              <Badge tone={audit.verified ? "accent" : "low"} data-testid="audit-verdict">{audit.verified ? `chain verified · ${audit.entries} entries` : `TAMPERING at entry ${audit.broken_at}`}</Badge>
            </div>
            {!audit.verified && <p className="mb-2 text-sm text-confidence-low" role="alert">{audit.reason}</p>}
            <p className="mb-2 font-mono text-[11px] text-neutral-500">head {audit.head.slice(0, 16)}… (copy this somewhere safe to detect later rewrites)</p>
            <ul className="max-h-60 space-y-0.5 overflow-auto font-mono text-[12px] text-neutral-400">
              {audit.items.map((i) => <li key={i.seq}>#{i.seq} {i.ts.slice(0, 19)} {i.action} {i.subject.slice(0, 8)}</li>)}
            </ul>
          </Card>
        )}
      </main>
    </>
  );
}
