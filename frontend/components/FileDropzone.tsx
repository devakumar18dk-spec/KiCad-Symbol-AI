"use client";

import { useCallback, useRef, useState } from "react";
import { cn } from "@/lib/utils";

interface FileDropzoneProps {
  accept: string;
  multiple?: boolean;
  files: File[];
  onChange: (files: File[]) => void;
  hint: string;
  emptyLabel: string;
  compact?: boolean;
}

function UploadGlyph({ active }: { active: boolean }) {
  return (
    <svg
      width="30"
      height="30"
      viewBox="0 0 24 24"
      fill="none"
      className={cn("mx-auto mb-2 transition-transform duration-300", active && "scale-110")}
    >
      <path
        d="M12 16V4M12 4L7 9M12 4L17 9"
        stroke={active ? "rgb(var(--accent-500))" : "rgb(var(--n-500))"}
        strokeWidth="1.8"
        strokeLinecap="round"
        strokeLinejoin="round"
        className="transition-colors"
      />
      <path
        d="M4 15v3a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-3"
        stroke={active ? "rgb(var(--accent-500))" : "rgb(var(--n-500))"}
        strokeWidth="1.8"
        strokeLinecap="round"
        className="transition-colors"
      />
    </svg>
  );
}

export function FileDropzone({ accept, multiple, files, onChange, hint, emptyLabel, compact = false }: FileDropzoneProps) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [dragOver, setDragOver] = useState(false);

  const handleFiles = useCallback(
    (list: FileList | null) => {
      if (!list) return;
      const next = Array.from(list);
      onChange(multiple ? [...files, ...next] : next.slice(0, 1));
    },
    [files, multiple, onChange]
  );

  function removeAt(index: number) {
    onChange(files.filter((_, i) => i !== index));
  }

  const active = dragOver || files.length > 0;

  return (
    <div>
      <div
        onClick={() => inputRef.current?.click()}
        onDragOver={(e) => {
          e.preventDefault();
          setDragOver(true);
        }}
        onDragLeave={() => setDragOver(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragOver(false);
          handleFiles(e.dataTransfer.files);
        }}
        role="button"
        tabIndex={0}
        onKeyDown={(e) => {
          if (e.key === "Enter" || e.key === " ") inputRef.current?.click();
        }}
        className={cn(
          compact ? "cursor-pointer rounded-lg border border-dashed px-3 py-5 text-center transition-all duration-200" : "cursor-pointer rounded-lg border border-dashed px-4 py-7 text-center transition-all duration-200",
          dragOver
            ? "scale-[1.01] border-accent-400 bg-accent-500/[0.06] shadow-accent"
            : "border-ink-600 hover:border-accent-500/50 hover:bg-ink-800/40"
        )}
      >
        <input
          ref={inputRef}
          type="file"
          accept={accept}
          multiple={multiple}
          className="hidden"
          onChange={(e) => handleFiles(e.target.files)}
        />
        <UploadGlyph active={active} />
        <p className="text-[13px] leading-snug text-neutral-300">
          {files.length === 0 ? emptyLabel : `${files.length} file${files.length > 1 ? "s" : ""} selected`}
        </p>
        <p className="mt-1 font-mono text-[11px] text-neutral-500">{hint}</p>
      </div>

      {files.length > 0 && (
        <ul className="mt-2 space-y-1.5">
          {files.map((file, index) => (
            <li
              key={`${file.name}-${index}`}
              className="animate-fade-up flex items-center justify-between rounded-md border border-ink-700/60 bg-ink-900/60 px-3 py-2 text-sm"
            >
              <span className="flex items-center gap-2 truncate text-neutral-300">
                <span className="glow-dot shrink-0" />
                {file.name}
              </span>
              <button
                type="button"
                onClick={(e) => {
                  e.stopPropagation();
                  removeAt(index);
                }}
                className="ml-3 shrink-0 text-neutral-500 transition-colors hover:text-confidence-low"
                aria-label={`Remove ${file.name}`}
              >
                Remove
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
