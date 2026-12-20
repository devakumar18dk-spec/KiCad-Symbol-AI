"use client";

import { useRef, useState } from "react";
import type { FootprintResult } from "@/lib/footprintApi";

export type LayerKey = "copper" | "paste" | "silk" | "fab" | "court" | "labels";
export const LAYERS: { key: LayerKey; label: string; color: string }[] = [
  { key: "copper", label: "F.Cu", color: "var(--cv-cu)" },
  { key: "paste", label: "F.Paste", color: "var(--cv-paste)" },
  { key: "silk", label: "F.SilkS", color: "var(--cv-silk)" },
  { key: "fab", label: "F.Fab", color: "var(--cv-fab)" },
  { key: "court", label: "F.CrtYd", color: "var(--cv-court)" },
  { key: "labels", label: "Pad #", color: "rgb(var(--n-50))" },
];
const COLOR = Object.fromEntries(LAYERS.map((l) => [l.key, l.color])) as Record<LayerKey, string>;

function lineLayer(layer: string): LayerKey {
  if (layer.includes("SilkS")) return "silk";
  if (layer.includes("CrtYd")) return "court";
  return "fab";
}

interface Props {
  fp: FootprintResult;
  visible: Record<LayerKey, boolean>;
  grid: number; // mm
}

/** SVG canvas with wheel zoom, drag pan and a measurable grid. y grows downward, as in KiCad. */
export function FootprintCanvas({ fp, visible, grid }: Props) {
  const [x0, y0, x1, y1] = fp.courtyard;
  const margin = 1;
  const base = { x: x0 - margin, y: y0 - margin, w: x1 - x0 + 2 * margin, h: y1 - y0 + 2 * margin };
  const [zoom, setZoom] = useState(1);
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const drag = useRef<{ sx: number; sy: number; px: number; py: number } | null>(null);
  const svgRef = useRef<SVGSVGElement>(null);

  const w = base.w / zoom;
  const h = base.h / zoom;
  const vx = base.x + (base.w - w) / 2 + pan.x;
  const vy = base.y + (base.h - h) / 2 + pan.y;

  function onPointerDown(e: React.PointerEvent) {
    drag.current = { sx: e.clientX, sy: e.clientY, px: pan.x, py: pan.y };
    (e.currentTarget as Element).setPointerCapture(e.pointerId);
  }
  function onPointerMove(e: React.PointerEvent) {
    if (!drag.current || !svgRef.current) return;
    const r = svgRef.current.getBoundingClientRect();
    const scale = Math.max(w / r.width, h / r.height);
    setPan({ x: drag.current.px - (e.clientX - drag.current.sx) * scale, y: drag.current.py - (e.clientY - drag.current.sy) * scale });
  }
  const clamp = (z: number) => Math.min(40, Math.max(0.3, z));

  return (
    <div className="relative">
      <svg
        ref={svgRef}
        viewBox={`${vx} ${vy} ${w} ${h}`}
        className="h-[460px] w-full cursor-grab touch-none rounded-md bg-[var(--cv-bg)] active:cursor-grabbing"
        role="img"
        aria-label={`Footprint canvas ${fp.name}`}
        data-testid="fp-canvas"
        data-zoom={zoom.toFixed(2)}
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={() => { drag.current = null; }}
        onWheel={(e) => setZoom((z) => clamp(z * (e.deltaY < 0 ? 1.15 : 1 / 1.15)))}
      >
        <defs>
          <pattern id="fp-grid" width={grid} height={grid} patternUnits="userSpaceOnUse">
            <path d={`M ${grid} 0 L 0 0 0 ${grid}`} fill="none" stroke="rgb(var(--n-50) / 0.08)" strokeWidth={0.02 / Math.sqrt(zoom)} />
          </pattern>
        </defs>
        <rect x={vx - 100} y={vy - 100} width={w + 200} height={h + 200} fill="url(#fp-grid)" />
        <line x1={-1} y1={0} x2={1} y2={0} stroke="rgb(var(--accent-500))" strokeWidth={0.03} opacity={0.6} />
        <line x1={0} y1={-1} x2={0} y2={1} stroke="rgb(var(--accent-500))" strokeWidth={0.03} opacity={0.6} />

        {visible.court && (
          <rect x={x0} y={y0} width={x1 - x0} height={y1 - y0} fill="none" stroke={COLOR.court} strokeWidth={0.05} strokeDasharray="0.3 0.2" data-layer="court" />
        )}
        {fp.lines.map((l, i) => {
          const k = lineLayer(l.layer);
          if (!visible[k] || k === "court") return null;
          return <line key={i} data-layer={k} x1={l.x1} y1={l.y1} x2={l.x2} y2={l.y2} stroke={COLOR[k]} strokeWidth={Math.max(l.width, 0.06)} strokeLinecap="round" />;
        })}
        {visible.silk && fp.circles.map((c, i) => <circle key={i} data-layer="silk" cx={c.cx} cy={c.cy} r={c.radius} fill={COLOR.silk} />)}
        {fp.pads.map((p, i) => {
          const isPaste = p.layers?.length === 1 && p.layers[0] === "F.Paste";
          if (isPaste ? !visible.paste : !visible.copper) return null;
          const rx = p.shape === "oval" ? Math.min(p.width, p.height) / 2 : p.shape === "roundrect" ? Math.min(p.width, p.height) * 0.25 : 0;
          return (
            <g key={i} data-layer={isPaste ? "paste" : "copper"} data-pad={p.number}>
              <rect x={p.x - p.width / 2} y={p.y - p.height / 2} width={p.width} height={p.height} rx={rx}
                fill={isPaste ? "none" : COLOR.copper} fillOpacity={0.85}
                stroke={isPaste ? COLOR.paste : "none"} strokeWidth={0.04} />
              {p.drill ? <circle cx={p.x} cy={p.y} r={p.drill / 2} fill="var(--cv-hole)" /> : null}
              {visible.labels && p.number && !isPaste && Math.min(p.width, p.height) >= 0.25 ? (
                <text x={p.x} y={p.y} fontSize={Math.min(0.6, Math.min(p.width, p.height) * 0.7)} fill="#fff" textAnchor="middle" dominantBaseline="central" style={{ pointerEvents: "none" }}>{p.number}</text>
              ) : null}
            </g>
          );
        })}
      </svg>
      <div className="absolute right-2 top-2 flex gap-1 font-mono text-[12px]">
        <button type="button" aria-label="Zoom in" className="rounded border border-ink-600 bg-ink-900/90 px-2 py-1 hover:text-accent-300" onClick={() => setZoom((z) => clamp(z * 1.4))}>+</button>
        <button type="button" aria-label="Zoom out" className="rounded border border-ink-600 bg-ink-900/90 px-2 py-1 hover:text-accent-300" onClick={() => setZoom((z) => clamp(z / 1.4))}>&minus;</button>
        <button type="button" aria-label="Reset view" className="rounded border border-ink-600 bg-ink-900/90 px-2 py-1 hover:text-accent-300" onClick={() => { setZoom(1); setPan({ x: 0, y: 0 }); }}>fit</button>
      </div>
      <div className="absolute bottom-2 left-2 rounded bg-ink-900/80 px-2 py-0.5 font-mono text-[11px] text-neutral-400">
        grid {grid} mm &middot; {(x1 - x0).toFixed(2)} &times; {(y1 - y0).toFixed(2)} mm courtyard
      </div>
    </div>
  );
}
