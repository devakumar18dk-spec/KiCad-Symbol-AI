"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { createProject, extractPins, ApiError } from "@/lib/api";
import { Button } from "@/components/ui/Button";
import { Input } from "@/components/ui/Input";
import { FileDropzone } from "@/components/FileDropzone";
import { ProviderPicker } from "@/components/ProviderPicker";
import { describeSource, fetchDatasheet } from "@/lib/datasheetApi";
import { cn } from "@/lib/utils";

type Stage = "idle" | "uploading" | "extracting" | "error";

function Field({ label, hint, children }: { label: string; hint?: React.ReactNode; children: React.ReactNode }) {
  return (
    <div className="min-w-0">
      <div className="mb-1.5 flex items-baseline justify-between gap-2">
        <label className="text-[13px] font-semibold text-neutral-200">{label}</label>
        {hint}
      </div>
      {children}
    </div>
  );
}

export function UploadForm() {
  const router = useRouter();
  const [partNumber, setPartNumber] = useState("");
  const [reference, setReference] = useState("U");
  const [datasheet, setDatasheet] = useState<File[]>([]);
  const [images, setImages] = useState<File[]>([]);
  const [provider, setProvider] = useState<string | null>(null);
  const [stage, setStage] = useState<Stage>("idle");
  const [error, setError] = useState<string | null>(null);
  const [finding, setFinding] = useState(false);
  const [sampling, setSampling] = useState(false);
  const [findMessage, setFindMessage] = useState<{ text: string; tone: "ok" | "info" | "error" } | null>(null);

  const canSubmit = partNumber.trim().length > 0 && datasheet.length === 1 && images.length >= 2 && images.length <= 3;

  async function handleFind() {
    if (!partNumber.trim() || finding) return;
    setFinding(true);
    setFindMessage(null);
    try {
      const { result, file } = await fetchDatasheet(partNumber.trim());
      if (file) {
        setDatasheet([file]);
        setFindMessage({ text: describeSource(result), tone: "ok" });
      } else {
        setFindMessage({ text: result.note || "No datasheet found. Upload the PDF yourself.", tone: "info" });
      }
    } catch (err) {
      setFindMessage({ text: err instanceof Error ? err.message : "Could not look up the datasheet.", tone: "error" });
    } finally {
      setFinding(false);
    }
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!canSubmit) return;
    setError(null);
    setStage("uploading");
    try {
      const uploadResult = await createProject({
        partNumber: partNumber.trim(),
        reference: reference.trim() || "U",
        datasheet: datasheet[0],
        images,
      });
      const projectId = uploadResult.project.id;
      setStage("extracting");
      await extractPins(projectId, provider);
      router.push(`/editor?project=${projectId}`);
    } catch (err) {
      setStage("error");
      setError(err instanceof ApiError ? err.message : "Something unexpected went wrong. Please try again.");
    }
  }

  const busy = stage === "uploading" || stage === "extracting";

  async function handleSample() {
    setSampling(true);
    setError(null);
    try {
      const r = await fetch("/api/demo/sample", { method: "POST" });
      if (!r.ok) throw new Error(`The sample part could not be created (${r.status}).`);
      const j = await r.json();
      router.push(`/editor?project=${j.project_id}`);
    } catch (e) {
      setError(e instanceof Error ? e.message : "The sample part could not be created.");
      setSampling(false);
    }
  }

  return (
    <form onSubmit={handleSubmit} className="space-y-4">
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-[2fr_1fr]">
        <Field label="Part number">
          <Input placeholder="e.g. LM358, ATmega328P-PU" value={partNumber} onChange={(e) => setPartNumber(e.target.value)} disabled={busy} required />
        </Field>
        <Field label="Reference">
          <Input placeholder="U" value={reference} onChange={(e) => setReference(e.target.value)} disabled={busy} maxLength={8} />
        </Field>
      </div>

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        <Field
          label="Datasheet PDF"
          hint={<button type="button" onClick={handleFind} disabled={busy || finding || !partNumber.trim()} className="text-[12px] font-medium text-accent-400 hover:underline disabled:cursor-not-allowed disabled:text-neutral-500 disabled:no-underline">{finding ? "Searching…" : "Find it for me"}</button>}
        >
          {findMessage && (
            <p role="status" className={cn("mb-1.5 text-[12px]", findMessage.tone === "error" ? "text-confidence-low" : findMessage.tone === "ok" ? "text-ok-300" : "text-neutral-400")}>
              {findMessage.text}
            </p>
          )}
          <FileDropzone compact accept="application/pdf" files={datasheet} onChange={(files) => { setDatasheet(files); setFindMessage(null); }} hint="One PDF, up to 25 MB" emptyLabel="Drop the datasheet, or click to browse" />
        </Field>
        <Field label="Pinout images">
          <FileDropzone compact accept="image/png,image/jpeg,image/webp" multiple files={images} onChange={setImages} hint="2 to 3 screenshots of the pinout" emptyLabel="Drop pinout images, or click to browse" />
        </Field>
      </div>

      <Field label="AI vision provider">
        <ProviderPicker value={provider} onChange={setProvider} />
      </Field>

      {error && (
        <div className="animate-fade-up rounded-md border border-confidence-low/40 bg-confidence-low/10 px-4 py-3 text-sm text-confidence-low" role="alert">
          {error}
        </div>
      )}

      <Button type="submit" disabled={!canSubmit || busy} className="w-full">
        {stage === "uploading" && "Uploading files…"}
        {stage === "extracting" && "Extracting pins with AI…"}
        {(stage === "idle" || stage === "error") && "Generate symbol and footprint"}
      </Button>
      {busy && (
        <p className="text-center text-[12px] text-neutral-500">
          {stage === "extracting" ? "Reading the pinout images and cross-checking against the datasheet…" : "Sending files to the backend…"}
        </p>
      )}

      <div className="flex items-center gap-3 border-t border-ink-700 pt-4">
        <p className="flex-1 text-[13px] leading-snug text-neutral-400">No files handy? Open a ready-made LM358 and try every step, no AI key needed.</p>
        <Button type="button" variant="secondary" size="sm" disabled={busy || sampling} onClick={() => void handleSample()} data-testid="sample-part">
          {sampling ? "Opening…" : "Try the sample part"}
        </Button>
      </div>
    </form>
  );
}
