import { Badge } from "@/components/ui/Card";
import { PROVIDER_LABELS } from "@/lib/utils";

interface WarningsPanelProps {
  warnings: string[];
  providerUsage: Record<string, string>;
}

export function WarningsPanel({ warnings, providerUsage }: WarningsPanelProps) {
  const distinctProviders = Array.from(new Set(Object.values(providerUsage)));

  return (
    <div className="space-y-4">
      {distinctProviders.length > 0 && (
        <div>
          <div className="label-eyebrow mb-2">Extracted with</div>
          <div className="flex flex-wrap gap-1.5">
            {distinctProviders.map((p) => (
              <Badge key={p} tone="accent">{PROVIDER_LABELS[p] ?? p}</Badge>
            ))}
          </div>
          {distinctProviders.length > 1 && (
            <p className="mt-1.5 text-[13px] text-neutral-500">
              Different images used different providers due to automatic fallback.
            </p>
          )}
        </div>
      )}

      {warnings.length > 0 ? (
        <div>
          <div className="label-eyebrow mb-2">Review notes ({warnings.length})</div>
          <ul className="space-y-1.5">
            {warnings.map((w, i) => (
              <li key={i} className="rounded-md border border-confidence-medium/30 bg-confidence-medium/5 px-3 py-2 text-[13px] leading-relaxed text-neutral-300">
                {w}
              </li>
            ))}
          </ul>
        </div>
      ) : (
        <p className="text-[13px] text-neutral-500">No conflicts found between AI vision, OCR, and the datasheet.</p>
      )}
    </div>
  );
}
