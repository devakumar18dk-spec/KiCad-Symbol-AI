import { ApiError } from "@/lib/api";

export interface TeamRole { id: string; name: string; role: string }
export interface Me { id: string; email: string; name: string; is_admin: boolean; teams: TeamRole[] }
export interface Member { user_id: string; name: string; email: string; role: string }
export interface ReviewView {
  id: string; part_number: string; state: "draft" | "in_review" | "approved" | "published"; note: string;
  team_id: string | null; team_name: string | null; your_role: string | null; approved_content_current: boolean;
  can: { edit: boolean; submit: boolean; review: boolean; publish: boolean };
}
export interface AuditView {
  verified: boolean; entries: number; head: string; broken_at: number | null; reason: string;
  items: { seq: number; ts: string; actor: string; action: string; subject: string; detail: Record<string, unknown>; hash: string }[];
}

export const ROLES = ["viewer", "editor", "reviewer", "owner"] as const;

async function call<T>(url: string, init?: RequestInit): Promise<T> {
  const r = await fetch(url, init);
  if (!r.ok) {
    let detail = `Request failed (${r.status})`;
    try { const j = await r.json(); if (typeof j.detail === "string") detail = j.detail; } catch { /* keep default */ }
    throw new ApiError(r.status, detail);
  }
  return r.status === 204 ? (undefined as T) : r.json();
}
const post = <T,>(url: string, body?: unknown) =>
  call<T>(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: body === undefined ? undefined : JSON.stringify(body) });
const put = <T,>(url: string, body: unknown) =>
  call<T>(url, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

export const getAuthStatus = () => call<{ auth_enabled: boolean; registration_open: boolean }>("/api/auth/status");
export const getMe = () => call<Me>("/api/auth/me");
export const login = (email: string, password: string) => post<Me>("/api/auth/login", { email, password });
export const register = (email: string, name: string, password: string) => post<Me>("/api/auth/register", { email, name, password });
export const logout = () => post<void>("/api/auth/logout");

export const listTeams = () => call<TeamRole[]>("/api/teams");
export const createTeam = (name: string) => post<TeamRole>("/api/teams", { name });
export const getMembers = (teamId: string) => call<Member[]>(`/api/teams/${teamId}/members`);
export const setMember = (teamId: string, email: string, role: string) => put<Member[]>(`/api/teams/${teamId}/members`, { email, role });
export const removeMember = (teamId: string, userId: string) => call<unknown>(`/api/teams/${teamId}/members/${userId}`, { method: "DELETE" });

export const getReview = (id: string) => call<ReviewView>(`/api/review/${id}`);
export const setPartTeam = (id: string, teamId: string | null) => put<ReviewView>(`/api/review/${id}/team`, { team_id: teamId });
export const reviewAction = (id: string, action: "submit" | "withdraw" | "approve" | "reject" | "publish" | "unpublish", note = "") =>
  post<ReviewView>(`/api/review/${id}/${action}`, action === "reject" || note ? { note } : undefined);
export const getQueue = (state: string) => call<ReviewView[]>(`/api/review/queue?state=${state}`);
export const getAudit = () => call<AuditView>("/api/admin/audit?limit=30");

export const STATE_LABEL: Record<ReviewView["state"], string> = { draft: "Draft", in_review: "In review", approved: "Approved", published: "Published" };

/**
 * Live updates (Server-Sent Events). EventSource reconnects by itself and sends the session cookie.
 * Returns a function that closes the stream.
 */
export function subscribeLive(onEvent: (e: { kind: string; project_id: string; state: string; action: string; part_number: string; actor: string }) => void): () => void {
  if (typeof EventSource === "undefined") return () => {};
  const es = new EventSource("/api/events");
  es.addEventListener("review", (m) => {
    try { onEvent(JSON.parse((m as MessageEvent).data)); } catch { /* ignore a malformed frame */ }
  });
  return () => es.close();
}
