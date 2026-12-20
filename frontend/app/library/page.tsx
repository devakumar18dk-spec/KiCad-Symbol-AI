"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { AppHeader } from "@/components/AppHeader";
import { Card } from "@/components/ui/Card";
import { Input } from "@/components/ui/Input";
import {
  browseLibrary, deletePart, downloadAllUrl, downloadUrl, listTags, parseTagInput, saveTags,
  type LibraryItem, type LibrarySort, type TagCount,
} from "@/lib/libraryApi";

const PAGE = 20;
const FORMAT_LABEL: Record<string, string> = { kicad: "KiCad", eagle: "EAGLE", easyeda: "EasyEDA" };

export default function LibraryPage() {
  const [q, setQ] = useState("");
  const [debounced, setDebounced] = useState("");
  const [tag, setTag] = useState<string | null>(null);
  const [sort, setSort] = useState<LibrarySort>("recent");
  const [offset, setOffset] = useState(0);
  const [items, setItems] = useState<LibraryItem[]>([]);
  const [total, setTotal] = useState(0);
  const [tags, setTags] = useState<TagCount[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    // Only a CHANGED query goes back to page 1 (the first run on mount must not undo a page click).
    const t = setTimeout(() => {
      setDebounced((prev) => {
        if (prev !== q) setOffset(0);
        return q;
      });
    }, 250);
    return () => clearTimeout(t);
  }, [q]);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [page, tagList] = await Promise.all([browseLibrary({ q: debounced, tag, sort, limit: PAGE, offset }), listTags()]);
      setItems(page.items);
      setTotal(page.total);
      setTags(tagList);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load the library.");
    } finally {
      setLoading(false);
    }
  }, [debounced, tag, sort, offset]);

  useEffect(() => { void load(); }, [load]);

  async function remove(item: LibraryItem) {
    if (!window.confirm(`Delete ${item.part_number} from the library? This cannot be undone.`)) return;
    try {
      await deletePart(item.id);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not delete.");
    }
  }

  const pages = Math.max(1, Math.ceil(total / PAGE));
  const page = Math.floor(offset / PAGE) + 1;

  return (
    <>
      <AppHeader compact />
      <main className="mx-auto max-w-7xl px-6 py-10">
        <header className="mb-6">
          <div className="label-eyebrow mb-1">Part library</div>
          <h1 className="text-2xl font-semibold text-neutral-50">Every part you have generated</h1>
          <p className="mt-1 text-sm text-neutral-400">Search by part number, tag, manufacturer, description or pin name. Downloads come from the saved symbol: no AI is run again.</p>
        </header>

        <div className="mb-4 flex flex-wrap items-center gap-3">
          <Input aria-label="Search parts" placeholder="Search: lm358, op-amp, sda ..." value={q} onChange={(e) => setQ(e.target.value)} className="max-w-md" />
          <select
            aria-label="Sort"
            value={sort}
            onChange={(e) => { setSort(e.target.value as LibrarySort); setOffset(0); }}
            className="rounded-md border border-ink-600 bg-ink-900/80 px-3 py-2.5 text-sm text-neutral-100"
          >
            <option value="recent">Newest first</option>
            <option value="updated">Recently edited</option>
            <option value="name">Part number A-Z</option>
          </select>
          <span className="font-mono text-[12px] text-neutral-500" aria-live="polite">{loading ? "Loading…" : `${total} part${total === 1 ? "" : "s"}`}</span>
        </div>

        {tags.length > 0 && (
          <div className="mb-6 flex flex-wrap gap-1.5" aria-label="Filter by tag">
            {tag && (
              <button type="button" onClick={() => { setTag(null); setOffset(0); }} className="rounded-full border border-ink-600 px-2.5 py-0.5 font-mono text-[11px] text-neutral-300 hover:text-accent-300">
                clear filter
              </button>
            )}
            {tags.map((t) => (
              <button
                key={t.tag}
                type="button"
                aria-pressed={tag === t.tag}
                onClick={() => { setTag(tag === t.tag ? null : t.tag); setOffset(0); }}
                className={"rounded-full border px-2.5 py-0.5 font-mono text-[11px] " + (tag === t.tag ? "border-accent-500 bg-accent-500 text-on-accent" : "border-ink-600 text-neutral-400 hover:text-accent-300")}
              >
                {t.tag} <span className="opacity-70">{t.count}</span>
              </button>
            ))}
          </div>
        )}

        {error && <p className="mb-4 text-sm text-confidence-low" role="alert">{error}</p>}

        {!loading && items.length === 0 && !error && (
          <Card className="text-sm text-neutral-400">
            {debounced || tag ? "No parts match this search." : <>No parts yet. <Link href="/" className="text-accent-400 hover:underline">Generate your first part</Link>.</>}
          </Card>
        )}

        <ul className="space-y-3">
          {items.map((item) => (
            <PartRow key={item.id} item={item} onChanged={load} onDelete={() => remove(item)} />
          ))}
        </ul>

        {pages > 1 && (
          <nav className="mt-6 flex items-center gap-3 font-mono text-[12px] text-neutral-400" aria-label="Pages">
            <button type="button" disabled={page <= 1} onClick={() => setOffset((page - 2) * PAGE)} className="rounded border border-ink-600 px-3 py-1 disabled:opacity-40">Previous</button>
            <span>Page {page} of {pages}</span>
            <button type="button" disabled={page >= pages} onClick={() => setOffset(page * PAGE)} className="rounded border border-ink-600 px-3 py-1 disabled:opacity-40">Next</button>
          </nav>
        )}
      </main>
    </>
  );
}

function PartRow({ item, onChanged, onDelete }: { item: LibraryItem; onChanged: () => void; onDelete: () => void }) {
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState(item.tags.join(", "));
  const [err, setErr] = useState<string | null>(null);

  async function save() {
    try {
      await saveTags(item.id, parseTagInput(text));
      setEditing(false);
      setErr(null);
      onChanged();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Could not save tags.");
    }
  }

  return (
    <li>
      <Card className="flex flex-wrap items-start justify-between gap-4" data-part={item.part_number}>
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-baseline gap-3">
            <Link href={`/editor?project=${item.id}`} className="font-mono text-lg font-semibold text-neutral-50 hover:text-accent-300">{item.part_number}</Link>
            <span className="font-mono text-[11px] uppercase tracking-wide text-neutral-500">
              {item.has_symbol ? `${item.pin_count} pins${item.unit_count > 1 ? ` · ${item.unit_count} units` : ""}` : "no symbol yet"} · {item.status}
            </span>
          </div>
          {(item.description || item.manufacturer) && (
            <p className="mt-1 text-sm text-neutral-400">{[item.manufacturer, item.description].filter(Boolean).join(" — ")}</p>
          )}
          <div className="mt-2 flex flex-wrap items-center gap-1.5">
            {editing ? (
              <>
                <Input aria-label={`Tags for ${item.part_number}`} value={text} onChange={(e) => setText(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") void save(); }} placeholder="comma separated: op-amp, ti" className="max-w-xs py-1.5" />
                <button type="button" onClick={() => void save()} className="font-mono text-[12px] text-accent-300 hover:underline">Save tags</button>
                <button type="button" onClick={() => { setEditing(false); setText(item.tags.join(", ")); setErr(null); }} className="font-mono text-[12px] text-neutral-500 hover:underline">Cancel</button>
              </>
            ) : (
              <>
                {item.tags.map((t) => <span key={t} className="rounded-full border border-ink-600 px-2 py-0.5 font-mono text-[11px] text-neutral-300">{t}</span>)}
                <button type="button" onClick={() => { setText(item.tags.join(", ")); setEditing(true); }} className="font-mono text-[11px] text-neutral-500 hover:text-accent-300">
                  {item.tags.length ? "edit tags" : "+ add tags"}
                </button>
              </>
            )}
          </div>
          {err && <p className="mt-1 text-[12px] text-confidence-low" role="alert">{err}</p>}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {item.formats.map((f) => (
            <a key={f} href={downloadUrl(item.id, f)} download className="rounded-md border border-accent-500/40 px-2.5 py-1 font-mono text-[12px] text-accent-300 hover:bg-accent-500/10">{FORMAT_LABEL[f] ?? f}</a>
          ))}
          {item.formats.length > 0 && <a href={downloadAllUrl(item.id)} download className="rounded-md border border-ink-600 px-2.5 py-1 font-mono text-[12px] text-neutral-300 hover:text-accent-300">All (.zip)</a>}
          <button type="button" onClick={onDelete} className="px-1 text-neutral-500 hover:text-confidence-low" aria-label={`Delete ${item.part_number}`}>&#10005;</button>
        </div>
      </Card>
    </li>
  );
}
