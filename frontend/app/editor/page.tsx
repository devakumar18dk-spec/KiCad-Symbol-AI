"use client";

import { Suspense, useCallback, useEffect, useState } from "react";
import dynamic from "next/dynamic";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { ApiError, getProject, getSymbol, updateSymbol } from "@/lib/api";
import { ProjectLint } from "@/components/ProjectLint";
import { PartSheetLink } from "@/components/PartSheetLink";
import { ExportCenter } from "@/components/ExportCenter";
import { EXPORT_FORMATS, downloadUrlFor, exportSymbolAs, type ExportFormatKey } from "@/lib/exportApi";
import type { LayoutMode, Pin, Project, SymbolModel } from "@/lib/types";
import { Badge, Card } from "@/components/ui/Card";
import { Button } from "@/components/ui/Button";
import { AutoFootprintPanel } from "@/components/AutoFootprintPanel";
import { DatasheetViewer } from "@/components/DatasheetViewer";
import { FootprintPeek } from "@/components/FootprintPeek";
import { PinTable } from "@/components/PinTable";
import { WarningsPanel } from "@/components/WarningsPanel";
import { AppHeader } from "@/components/AppHeader";
import { FootprintPanel } from "@/components/FootprintPanel";
import { SelfCheckPanel } from "@/components/SelfCheckPanel";
import { UnitPanel } from "@/components/UnitPanel";
import { PackagePanel } from "@/components/PackagePanel";
import { ReviewPanel } from "@/components/ReviewPanel";
import { layoutSymbol } from "@/lib/layout";
import { autoFootprint, generateModel, getPackage } from "@/lib/packageApi";
import { getAuthStatus } from "@/lib/authApi";
import { cn, confidenceLevel, formatPercent } from "@/lib/utils";

type TabKey = "check" | "footprint" | "package" | "export" | "review";

const SymbolCanvas = dynamic(() => import("@/components/SymbolCanvas"), {
  ssr: false,
  loading: () => <div className="flex h-full min-h-[200px] items-center justify-center text-sm text-neutral-500">Rendering preview…</div>,
});

function EditorContent() {
  const searchParams = useSearchParams();
  const projectId = searchParams.get("project");

  const [project, setProject] = useState<Project | null>(null);
  const [symbol, setSymbol] = useState<SymbolModel | null>(null);
  const [selectedPin, setSelectedPin] = useState<string | null>(null);
  const [activeUnit, setActiveUnit] = useState(1);
  const [packageRev, setPackageRev] = useState(0);
  const [tab, setTab] = useState<TabKey>("check");
  const [footprintName, setFootprintName] = useState<string | null>(null);
  const [modelState, setModelState] = useState<{ has: boolean; stale: boolean; generated: boolean }>({ has: false, stale: false, generated: false });
  const [modelBusy, setModelBusy] = useState(false);
  const [authOn, setAuthOn] = useState(false);
  const [fpBusy, setFpBusy] = useState(false);
  const [fpNote, setFpNote] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [saveState, setSaveState] = useState<"idle" | "saving" | "saved" | "error">("idle");
  const [saveError, setSaveError] = useState<string | null>(null);
  const [exportState, setExportState] = useState<"idle" | "exporting" | "done" | "error">("idle");
  const [exportError, setExportError] = useState<string | null>(null);
  const [dirty, setDirty] = useState(false);
  const [format, setFormat] = useState<ExportFormatKey>("kicad");
  const [exportedFormat, setExportedFormat] = useState<ExportFormatKey>("kicad");
  const formatOption = EXPORT_FORMATS.find((f) => f.key === format) ?? EXPORT_FORMATS[0];
  const exportedOption = EXPORT_FORMATS.find((f) => f.key === exportedFormat) ?? EXPORT_FORMATS[0];

  useEffect(() => {
    if (!projectId) {
      setLoadError("No project specified.");
      setLoading(false);
      return;
    }
    Promise.all([getProject(projectId), getSymbol(projectId)])
      .then(([proj, sym]) => {
        setProject(proj);
        setSymbol(sym);
      })
      .catch((err) => setLoadError(err instanceof ApiError ? err.message : "Could not load this project."))
      .finally(() => setLoading(false));
  }, [projectId]);

  useEffect(() => { getAuthStatus().then((a) => setAuthOn(a.auth_enabled)).catch(() => undefined); }, []);

  useEffect(() => {
    if (!projectId) return;
    getPackage(projectId).then((st) => { setFootprintName(st.footprint_name); setModelState({ has: !!st.model, stale: !!st.model_stale, generated: !!st.model?.generated }); }).catch(() => undefined);
  }, [projectId, packageRev]);

  async function generateFootprintNow() {
    if (!projectId) return;
    setFpBusy(true); setFpNote(null);
    try {
      const r = await autoFootprint(projectId);
      if (r.applied && r.footprint_name) { setFootprintName(r.footprint_name); setPackageRev((n) => n + 1); }
      else { setFpNote("The datasheet fits more than one package: choose one in the Footprint tab."); setTab("footprint"); }
    } catch (e) {
      setFpNote(e instanceof Error ? e.message : "Could not read a package from the datasheet.");
    } finally { setFpBusy(false); }
  }

  async function generateModelNow() {
    if (!projectId) return;
    setModelBusy(true); setFpNote(null);
    try {
      const st = await generateModel(projectId);
      setModelState({ has: !!st.model, stale: !!st.model_stale, generated: !!st.model?.generated });
      setPackageRev((n) => n + 1);
    } catch (e) {
      setFpNote(e instanceof Error ? e.message : "Could not build the 3D model.");
    } finally { setModelBusy(false); }
  }

  const handlePinsChange = useCallback((pins: Pin[]) => {
    setSymbol((prev) => (prev ? layoutSymbol({ ...prev, pins }) : prev));
    setDirty(true);
    setSaveState("idle");
  }, []);

  // Show one unit at a time: its pins and its own body rectangle (each unit is laid out around its own origin).
  const unitCount = symbol?.units?.length ?? 1;
  const shownUnit = Math.min(activeUnit, unitCount);
  const unitBody = symbol?.units?.find((u) => u.unit === shownUnit);
  const shownSymbol: SymbolModel | null = symbol
    ? {
        ...symbol,
        pins: symbol.pins.filter((p) => (p.unit ?? 1) === shownUnit),
        body_width: unitBody?.width ?? symbol.body_width,
        body_height: unitBody?.height ?? symbol.body_height,
      }
    : null;

  /** Selecting a pin (table, self-check) jumps to the unit it lives in. */
  const handleSelectPin = useCallback((n: string | null) => {
    setSelectedPin(n);
    if (n) {
      const pin = symbol?.pins.find((p) => p.number === n);
      if (pin) setActiveUnit(pin.unit ?? 1);
    }
  }, [symbol]);

  const layoutMode: LayoutMode = symbol?.layout_mode ?? "number";

  /** Switch pin arrangement. Going back to "number" forgets the grouped order (resetOrder). */
  function handleLayoutMode(mode: LayoutMode) {
    if (!symbol || mode === layoutMode) return;
    setSymbol(layoutSymbol({ ...symbol, layout_mode: mode }, undefined, mode === "number"));
    setDirty(true);
    setSaveState("idle");
  }

  async function handleSave() {
    if (!projectId || !symbol) return;
    setSaveState("saving");
    setSaveError(null);
    try {
      const updated = await updateSymbol(projectId, symbol, true);
      setSymbol(updated);
      setDirty(false);
      setSaveState("saved");
    } catch (err) {
      setSaveState("error");
      setSaveError(err instanceof ApiError ? err.message : "Could not save changes.");
    }
  }

  async function handleExport() {
    if (!projectId) return;
    setExportState("exporting");
    setExportError(null);
    try {
      await exportSymbolAs(projectId, format);
      setExportedFormat(format);
      setExportState("done");
    } catch (err) {
      setExportState("error");
      setExportError(err instanceof ApiError ? err.message : "Could not export the symbol.");
    }
  }

  if (loading) return <CenteredMessage>Loading project…</CenteredMessage>;

  if (loadError || !symbol || !project) {
    return (
      <CenteredMessage>
        <p className="text-confidence-low">{loadError ?? "Something went wrong."}</p>
        <Link href="/" className="mt-3 inline-block text-accent-400 hover:underline">Start a new project</Link>
      </CenteredMessage>
    );
  }

  const avgConfidence = symbol.pins.length ? symbol.pins.reduce((t, p) => t + p.confidence, 0) / symbol.pins.length : 0;
  const reviewCount = symbol.pins.filter((p) => p.confidence < 0.6).length;
  const steps: { key: string; label: string; done: boolean; tab: TabKey }[] = [
    { key: "extract", label: "Pins extracted", done: true, tab: "check" },
    { key: "verify", label: "Pins verified", done: !dirty && (saveState === "saved" || reviewCount === 0), tab: "check" },
    { key: "footprint", label: "Footprint", done: !!footprintName, tab: "footprint" },
    { key: "model", label: "3D model", done: modelState.has && !modelState.stale, tab: "package" },
    { key: "export", label: "Exported", done: exportState === "done", tab: "export" },
  ];
  const tabs: { key: TabKey; label: string; badge?: string; tone?: "ok" | "warn" }[] = [
    { key: "check", label: "Check", badge: project.warnings.length ? String(project.warnings.length) : undefined, tone: "warn" },
    { key: "footprint", label: "Footprint", badge: footprintName ? "✓" : undefined, tone: "ok" },
    { key: "package", label: "3D & package", badge: modelState.has && !modelState.stale ? "✓" : undefined, tone: "ok" },
    { key: "export", label: "Export", badge: exportState === "done" ? "✓" : undefined, tone: "ok" },
    ...(authOn ? [{ key: "review" as TabKey, label: "Review" }] : []),
  ];
  const firstReview = symbol.pins.find((p) => p.confidence < 0.6);
  const next = dirty
    ? { text: "You have unsaved changes. Save them before checking the footprint or exporting.", label: "Save changes", run: () => void handleSave() }
    : firstReview
    ? { text: `${reviewCount} pin${reviewCount > 1 ? "s" : ""} read with low confidence. Check ${reviewCount > 1 ? "them" : "it"} against the datasheet page.`, label: `Show pin ${firstReview.number}`, run: () => handleSelectPin(firstReview.number) }
    : !footprintName
    ? { text: "Pins look good. Build the matching footprint from the datasheet's package outline.", label: fpBusy ? "Reading…" : "Generate footprint", run: () => void generateFootprintNow() }
    : !modelState.has || modelState.stale
    ? { text: modelState.stale ? "The footprint changed. Rebuild the 3D model so it matches the pads." : "Footprint done. Build the 3D model from it: body, leads and pin 1 marker.", label: modelBusy ? "Building…" : modelState.stale ? "Rebuild 3D model" : "Generate 3D model", run: () => void generateModelNow() }
    : exportState !== "done"
    ? { text: "Symbol, footprint and 3D model are ready. Export for your EDA tool.", label: "Open export", run: () => setTab("export") }
    : { text: "Exported. Download another format, or adjust the 3D placement.", label: "3D & package", run: () => setTab("package") };
  const pane = (key: TabKey) => cn("space-y-4", tab === key ? "block" : "hidden");

  return (
    <>
      <AppHeader compact />
      <main className="flex flex-col gap-3 px-4 py-3 lg:h-[calc(100vh-53px)]">
        {/* ── toolbar ─────────────────────────────────────────── */}
        <div className="flex shrink-0 flex-wrap items-center gap-x-5 gap-y-2">
          <div className="min-w-0">
            <div className="flex items-center gap-2.5">
              <h1 className="truncate font-mono text-xl font-semibold text-neutral-50" data-testid="part-title">{project.part_number}</h1>
              <Badge tone="neutral">{symbol.pins.length} pins</Badge>
              {unitCount > 1 && <Badge tone="neutral">{unitCount} units</Badge>}
              <Badge tone={confidenceLevel(avgConfidence)}>{formatPercent(avgConfidence)} avg</Badge>
            </div>
          </div>

          <ol className="hidden items-center gap-1 xl:flex" aria-label="Progress">
            {steps.map((st, i) => (
              <li key={st.key} className="flex items-center gap-1">
                {i > 0 && <span className={cn("h-px w-5", st.done ? "bg-ok-500/60" : "bg-ink-700")} />}
                <button
                  type="button" onClick={() => setTab(st.tab)} data-done={st.done}
                  className={cn("flex items-center gap-1.5 rounded-full border px-2.5 py-1 font-mono text-[11px] transition-colors",
                    st.done ? "border-ok-500/50 bg-ok-500/10 text-ok-300" : "border-ink-700 text-neutral-500 hover:text-neutral-300")}
                >
                  <span className={cn("flex h-4 w-4 items-center justify-center rounded-full text-[10px]", st.done ? "bg-ok-500 text-on-accent" : "bg-ink-700 text-neutral-400")}>{st.done ? "✓" : i + 1}</span>
                  {st.label}
                </button>
              </li>
            ))}
          </ol>

          <div className="ml-auto flex flex-wrap items-center gap-2.5">
            <div className="inline-flex rounded-lg border border-accent-500/30 bg-ink-900/60 p-0.5" role="group" aria-label="Export format">
              {EXPORT_FORMATS.map((f) => (
                <button
                  key={f.key} type="button" title={f.hint} aria-pressed={format === f.key}
                  onClick={() => { setFormat(f.key); setExportState("idle"); setExportError(null); }}
                  className={cn("rounded-md px-2.5 py-1 font-mono text-[12px] transition-colors", format === f.key ? "bg-accent-500 text-on-accent shadow-accent" : "text-neutral-400 hover:text-accent-300")}
                >
                  {f.label}
                </button>
              ))}
            </div>
            <Button variant="secondary" size="sm" onClick={handleSave} disabled={saveState === "saving" || !dirty}>
              {saveState === "saving" ? "Saving…" : dirty ? "Save changes" : "Saved"}
            </Button>
            <Button size="sm" onClick={() => { setTab("export"); void handleExport(); }} disabled={exportState === "exporting" || dirty}>
              {exportState === "exporting" ? "Exporting…" : formatOption.buttonLabel}
            </Button>
          </div>
        </div>

        {(dirty || saveError) && (
          <p className="shrink-0 font-mono text-[12px] text-confidence-medium">
            {saveError ?? "You have unsaved changes: save before exporting."}
          </p>
        )}

        {/* ── workbench ───────────────────────────────────────── */}
        <div className="grid min-h-0 flex-1 grid-cols-1 gap-3 lg:grid-cols-[minmax(0,1fr)_minmax(380px,440px)]">
          <div className="grid min-h-0 grid-cols-1 gap-3 lg:overflow-y-auto xl:grid-cols-[minmax(0,1.45fr)_minmax(0,1fr)] xl:grid-rows-2 xl:overflow-visible">
            {/* symbol */}
            <Card bracketed className="flex min-h-[340px] flex-col overflow-hidden p-0 xl:min-h-0">
              <div className="window-chrome shrink-0 justify-between">
                <span className="text-[13px] font-semibold text-neutral-200">Symbol</span>
                <div className="flex items-center gap-2">
                  {unitCount > 1 && (
                    <div className="flex gap-1" role="tablist" aria-label="Units">
                      {Array.from({ length: unitCount }, (_, i) => i + 1).map((u) => (
                        <button
                          key={u} type="button" role="tab" aria-selected={shownUnit === u} onClick={() => setActiveUnit(u)}
                          className={cn("rounded px-2 py-0.5 text-[12px] transition-colors", shownUnit === u ? "bg-accent-500 text-on-accent" : "text-neutral-400 hover:text-accent-400")}
                        >
                          Unit {u}
                        </button>
                      ))}
                    </div>
                  )}
                  <div className="inline-flex rounded-md border border-ink-700 p-0.5" role="group" aria-label="Pin arrangement">
                    {([["number", "By number"], ["function", "By function"]] as [LayoutMode, string][]).map(([key, label]) => (
                      <button
                        key={key} type="button" aria-pressed={layoutMode === key} onClick={() => handleLayoutMode(key)}
                        title={key === "function" ? "Power, ground, control, buses and signals in separate blocks with a gap between them. Pin sides are not changed." : "Pins in pin-number order on each side"}
                        className={cn("rounded px-2 py-0.5 text-[12px] transition-colors", layoutMode === key ? "bg-accent-500 text-on-accent" : "text-neutral-400 hover:text-accent-400")}
                      >
                        {label}
                      </button>
                    ))}
                  </div>
                </div>
              </div>
              <div className="min-h-0 flex-1 p-2">
                <SymbolCanvas symbol={shownSymbol ?? symbol} selectedPinNumber={selectedPin} onSelectPin={handleSelectPin} />
              </div>
            </Card>

            {/* footprint */}
            <Card className="flex min-h-[300px] flex-col overflow-hidden p-0 xl:min-h-0">
              <div className="window-chrome shrink-0 justify-between">
                <span className="text-[13px] font-semibold text-neutral-200">Footprint</span>
                {footprintName ? <Badge tone="high">built from datasheet</Badge> : <Badge tone="neutral">not built</Badge>}
              </div>
              <div className="min-h-0 flex-1 p-3">
                <FootprintPeek projectId={project.id} revision={packageRev} generate={() => void generateFootprintNow()} busy={fpBusy} model={modelState} generateModel={() => void generateModelNow()} modelBusy={modelBusy} />
              </div>
            </Card>

            {/* pins */}
            <Card className="flex min-h-[320px] flex-col p-3 xl:min-h-0">
              <PinTable pins={symbol.pins} onChange={handlePinsChange} selectedPinNumber={selectedPin} onSelectPin={handleSelectPin} />
            </Card>

            {/* datasheet */}
            <Card className="flex min-h-[360px] flex-col p-3 xl:min-h-0">
              <div className="mb-2 text-[13px] font-semibold text-neutral-200">Datasheet</div>
              <div className="min-h-0 flex-1">
                <DatasheetViewer projectId={project.id} pinName={symbol.pins.find((p) => p.number === selectedPin)?.name} />
              </div>
            </Card>
          </div>

          {/* ── tools ─────────────────────────────────────────── */}
          <Card className="flex min-h-[480px] flex-col overflow-hidden p-0 lg:min-h-0">
            <div className="flex shrink-0 gap-0.5 border-b border-ink-700/70 bg-ink-900/60 px-2 pt-2" role="tablist" aria-label="Tools">
              {tabs.map((t) => (
                <button
                  key={t.key} type="button" role="tab" aria-selected={tab === t.key} data-testid={`tab-${t.key}`} onClick={() => setTab(t.key)}
                  className={cn("relative -mb-px flex items-center gap-1.5 rounded-t-md border border-b-0 px-3 py-2 font-mono text-[12px] transition-colors",
                    tab === t.key ? "border-ink-700/70 bg-ink-800 text-accent-300" : "border-transparent text-neutral-400 hover:text-neutral-200")}
                >
                  {t.label}
                  {t.badge && (
                    <span className={cn("rounded-full px-1.5 text-[10px]", t.tone === "ok" ? "bg-ok-500/20 text-ok-300" : "bg-confidence-medium/20 text-confidence-medium")}>{t.badge}</span>
                  )}
                </button>
              ))}
            </div>

            <div className="min-h-0 flex-1 overflow-y-auto p-3">
              <div className={pane("check")} role="tabpanel">
                <UnitPanel symbol={symbol} activeUnit={shownUnit} onActiveUnit={setActiveUnit} onApply={handlePinsChange} />
                <SelfCheckPanel projectId={project.id} symbol={symbol} onSelectPin={handleSelectPin} />
                <Card>
                  <WarningsPanel warnings={project.warnings} providerUsage={project.provider_usage} />
                </Card>
              </div>

              <div className={pane("footprint")} role="tabpanel">
                <AutoFootprintPanel projectId={project.id} onApplied={(name) => { setFootprintName(name); setPackageRev((n) => n + 1); }} />
                <FootprintPanel pinCount={symbol.pins.length} partNumber={project.part_number} projectId={project.id} onSavedToPackage={() => setPackageRev((n) => n + 1)} />
              </div>

              <div className={pane("package")} role="tabpanel">
                <PackagePanel projectId={project.id} revision={packageRev} />
              </div>

              <div className={pane("export")} role="tabpanel">
                {exportState === "done" && (
                  <Card className="animate-fade-up border-ok-500/40 bg-ok-500/5">
                    <p className="mb-1 text-sm text-neutral-200">Export ready.</p>
                    <p className="mb-3 text-[12px] text-neutral-400">{exportedOption.hint}</p>
                    <a href={downloadUrlFor(project.id, exportedFormat)} download>
                      <Button size="sm" className="w-full">Download {exportedOption.extension}</Button>
                    </a>
                  </Card>
                )}
                {exportError && <Card className="border-confidence-low/40 bg-confidence-low/5 text-sm text-confidence-low">{exportError}</Card>}
                <ExportCenter projectId={project.id} stale={dirty} revision={packageRev} />
                <PartSheetLink projectId={project.id} revision={packageRev} />
                <ProjectLint projectId={project.id} revision={packageRev} />
              </div>

              {authOn && (
                <div className={pane("review")} role="tabpanel">
                  <ReviewPanel projectId={project.id} />
                </div>
              )}
            </div>
            <div className="shrink-0 border-t border-ink-700 bg-ink-900/50 p-3" data-testid="next-step">
              <div className="mb-1.5 text-[12px] font-semibold text-neutral-400">Next step</div>
              <div className="flex items-center justify-between gap-3">
                <p className="text-[13px] leading-snug text-neutral-200">{next.text}</p>
                <Button size="sm" className="shrink-0" disabled={fpBusy} onClick={next.run}>{next.label}</Button>
              </div>
              {fpNote && <p className="mt-2 text-[12px] text-confidence-medium" role="status">{fpNote}</p>}
            </div>
          </Card>
        </div>
      </main>
    </>
  );
}

function CenteredMessage({ children }: { children: React.ReactNode }) {
  return (
    <main className="flex min-h-screen items-center justify-center px-6 text-center">
      <div>{children}</div>
    </main>
  );
}

export default function EditorPage() {
  return (
    <Suspense fallback={<CenteredMessage>Loading…</CenteredMessage>}>
      <EditorContent />
    </Suspense>
  );
}
