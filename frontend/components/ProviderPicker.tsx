"use client";

import { useEffect, useState } from "react";
import { listProviders } from "@/lib/api";
import type { ProviderStatus } from "@/lib/types";
import { PROVIDER_LABELS } from "@/lib/utils";
import { cn } from "@/lib/utils";

interface ProviderPickerProps {
  value: string | null;
  onChange: (value: string | null) => void;
}

export function ProviderPicker({ value, onChange }: ProviderPickerProps) {
  const [providers, setProviders] = useState<ProviderStatus[] | null>(null);
  const [loadError, setLoadError] = useState(false);

  useEffect(() => {
    listProviders().then(setProviders).catch(() => setLoadError(true));
  }, []);

  const configuredCount = providers?.filter((p) => p.configured).length ?? 0;

  return (
    <div>
      {loadError && <p className="text-sm text-confidence-low">Couldn&apos;t reach the backend to check provider status.</p>}
      {!providers && !loadError && <p className="text-sm text-neutral-500">Checking configured providers\u2026</p>}
      {providers && (
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            onClick={() => onChange(null)}
            className={optionClass(value === null)}
            title="Try providers in priority order, falling back automatically if one fails or runs out of quota"
          >
            Auto (recommended)
          </button>
          {providers.map((p) => (
            <button
              key={p.name}
              type="button"
              disabled={!p.configured}
              onClick={() => onChange(p.name)}
              className={optionClass(value === p.name)}
              title={p.configured ? undefined : `Set ${p.name.toUpperCase()}_API_KEY in backend/.env to enable`}
            >
              {PROVIDER_LABELS[p.name] ?? p.display_name}
              {!p.configured && <span className="ml-1.5 text-neutral-500">(not configured)</span>}
            </button>
          ))}
        </div>
      )}
      {providers && configuredCount === 0 && (
        <p className="mt-2 text-[12px] text-confidence-medium">
          No AI key is set, so extraction uses OCR only and is less accurate. Add a key in backend/.env, or open the sample part to see the full flow.
        </p>
      )}
      {providers && configuredCount > 1 && value === null && (
        <p className="mt-2 text-sm text-neutral-500">
          If the first provider runs out of quota, extraction will retry automatically with the next one.
        </p>
      )}
    </div>
  );
}

function optionClass(active: boolean) {
  return cn(
    "rounded-md border px-2.5 py-1 text-[13px] font-medium transition-all duration-150",
    active
      ? "border-accent-400 bg-accent-500/15 text-accent-300 shadow-[0_0_0_1px_rgb(var(--accent-500)/0.3)]"
      : "border-ink-600 bg-ink-900/60 text-neutral-300 hover:border-accent-500/40 hover:bg-ink-800/60",
    "disabled:cursor-not-allowed disabled:opacity-40 disabled:hover:border-ink-600 disabled:hover:bg-ink-900/60"
  );
}
