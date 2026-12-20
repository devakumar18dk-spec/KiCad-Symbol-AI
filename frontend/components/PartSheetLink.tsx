"use client";

/** Download the one-file PDF part sheet (footprint drawing, pin table and a verification status). */
export function PartSheetLink({ projectId, revision }: { projectId: string; revision?: number }) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-ink-700 bg-ink-900/60 px-3 py-2.5" data-testid="part-sheet">
      <p className="min-w-0 text-[12px] text-neutral-400">
        <span className="font-semibold text-neutral-100">Part sheet (PDF)</span> — footprint drawing, pin table and what was and was not checked. Print it for your review.
      </p>
      <a href={`/api/projects/${projectId}/part-sheet.pdf${revision ? `?v=${revision}` : ""}`} download data-testid="part-sheet-link"
        className="rounded-md bg-accent-500 px-3 py-1.5 text-[12px] font-semibold text-on-accent hover:bg-accent-400">Download part sheet</a>
    </div>
  );
}
