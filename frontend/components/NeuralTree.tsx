"use client";

import { cn } from "@/lib/utils";

export interface TreeCat { key: string; label: string; hue: string; leaves: { id: string; title: string; hue: string; cat: string }[] }

const W = 1200, H = 300;
const ROOT = { x: 120, y: 150 };
const NODE_X = 500, NODE_W = 190, NODE_H = 46;
const LEAF_X = 740;

/** Orthogonal trunk with a 45-degree branch out to each category node. */
function branch(y: number): string {
  const dy = y - ROOT.y;
  if (dy === 0) return `M ${ROOT.x + 62} ${ROOT.y} H ${NODE_X}`;
  const bx = 360, d = Math.abs(dy);
  return `M ${ROOT.x + 62} ${ROOT.y} H ${bx} L ${bx + d} ${y} H ${NODE_X}`;
}

/**
 * Hero "neural tree": a friendly IC at the root, copper branches to each category (the tabs),
 * and a leaf for every calculator. Signal pulses run along the branches.
 */
export function NeuralTree({ cats, active, onSelect, onJump }: {
  cats: TreeCat[]; active: string; onSelect: (key: string) => void; onJump: (id: string, catKey: string) => void;
}) {
  const n = cats.length;
  const ys = cats.map((_, i) => ROOT.y + (i - (n - 1) / 2) * 68);
  const pct = (x: number, y: number) => ({ left: `${(x / W) * 100}%`, top: `${(y / H) * 100}%` });

  return (
    <div className="relative w-full select-none [container-type:inline-size]" style={{ aspectRatio: `${W} / ${H}` }}>
      <svg viewBox={`0 0 ${W} ${H}`} className="absolute inset-0 h-full w-full" aria-hidden="true">
        <defs>
          <linearGradient id="nt-body" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" style={{ stopColor: "rgb(var(--toy-copper))", stopOpacity: 0.55 }} /><stop offset="1" style={{ stopColor: "rgb(var(--toy-copper))" }} />
          </linearGradient>
        </defs>
        {cats.map((c, i) => {
          const y = ys[i];
          const on = active === c.key;
          const leafStep = Math.min(30, 420 / Math.max(1, c.leaves.length));
          const endX = LEAF_X + (c.leaves.length - 1) * leafStep;
          const d = branch(y);
          return (
            <g key={c.key}>
              <path d={d} fill="none" style={{ stroke: `rgb(${c.hue})`, strokeOpacity: on ? 0.95 : 0.4, strokeWidth: on ? 6 : 4 }} strokeLinejoin="round" strokeLinecap="round" />
              <path d={`M ${NODE_X + NODE_W} ${y} H ${endX}`} fill="none" style={{ stroke: `rgb(${c.hue})`, strokeOpacity: on ? 0.8 : 0.35, strokeWidth: 3 }} strokeLinecap="round" />
              {!!c.leaves.length && (
                <>
                  <circle className="toy-pulse" r="6" style={{ fill: `rgb(${c.hue})`, opacity: 0.35 }}>
                    <animateMotion dur={`${3.4 + i * 0.5}s`} begin={`${i * 0.4}s`} repeatCount="indefinite" path={d} />
                  </circle>
                  <circle className="toy-pulse" r="3.2" fill="#fff" style={{ stroke: `rgb(${c.hue})`, strokeWidth: 1.5 }}>
                    <animateMotion dur={`${3.4 + i * 0.5}s`} begin={`${i * 0.4}s`} repeatCount="indefinite" path={d} />
                  </circle>
                  <circle className="toy-pulse" r="3" style={{ fill: `rgb(${c.hue})` }}>
                    <animateMotion dur={`${2.2 + i * 0.3}s`} begin={`${0.8 + i * 0.3}s`} repeatCount="indefinite" path={`M ${NODE_X + NODE_W} ${y} H ${endX}`} />
                  </circle>
                </>
              )}
            </g>
          );
        })}

        {/* root: a friendly chip */}
        <g transform={`translate(${ROOT.x} ${ROOT.y})`}>
          {[-34, -12, 12, 34].map((o) => <g key={o}><rect x={-72} y={o - 5} width="14" height="10" rx="3" style={{ fill: "rgb(var(--gold-400))", stroke: "rgb(var(--ink-600))", strokeWidth: 1.5 }} /><rect x={58} y={o - 5} width="14" height="10" rx="3" style={{ fill: "rgb(var(--gold-400))", stroke: "rgb(var(--ink-600))", strokeWidth: 1.5 }} /></g>)}
          <rect x="-60" y="-60" width="120" height="120" rx="26" style={{ fill: "url(#nt-body)", stroke: "color-mix(in srgb, rgb(var(--toy-copper)) 55%, black)", strokeWidth: 4 }} />
          <path d="M -46 -38 Q 0 -66 46 -38 Q 0 -48 -46 -38 Z" fill="#fff" opacity="0.55" />
          <circle cx="-42" cy="-42" r="5" fill="#fff" opacity="0.85" />
          <g className="toy-blink"><ellipse cx="-20" cy="-4" rx="11" ry="14" fill="#fff" stroke="rgb(0 0 0 / .35)" strokeWidth="2" /><circle cx="-17" cy="-2" r="6" fill="#241a2e" /><circle cx="-15" cy="-5" r="2" fill="#fff" /></g>
          <g className="toy-blink"><ellipse cx="20" cy="-4" rx="11" ry="14" fill="#fff" stroke="rgb(0 0 0 / .35)" strokeWidth="2" /><circle cx="23" cy="-2" r="6" fill="#241a2e" /><circle cx="25" cy="-5" r="2" fill="#fff" /></g>
          <path d="M -16 26 Q 0 42 16 26" fill="none" stroke="#241a2e" strokeWidth="4" strokeLinecap="round" />
          <ellipse cx="-34" cy="22" rx="7" ry="4.5" fill="#ff7f9c" opacity="0.55" /><ellipse cx="34" cy="22" rx="7" ry="4.5" fill="#ff7f9c" opacity="0.55" />
        </g>
      </svg>

      {/* category nodes = the tabs */}
      <div role="tablist" aria-label="Calculator categories">
        {cats.map((c, i) => {
          const on = active === c.key;
          return (
            <button
              key={c.key}
              role="tab"
              aria-selected={on}
              onClick={() => onSelect(c.key)}
              className={cn("toy-node absolute -translate-x-1/2 -translate-y-1/2 rounded-full text-center font-bold text-white focus-visible:outline-offset-4")}
              style={{
                ...pct(NODE_X + NODE_W / 2, ys[i]), width: `${(NODE_W / W) * 100}%`, height: `${(NODE_H / H) * 100}%`, fontSize: "clamp(10px, 1.35cqw, 17px)",
                textShadow: "0 1px 0 rgb(0 0 0 / .3)",
                border: `3px solid color-mix(in srgb, rgb(${c.hue}) 55%, black)`,
                background: `linear-gradient(180deg, color-mix(in srgb, rgb(${c.hue}) 62%, white), rgb(${c.hue}) 58%, color-mix(in srgb, rgb(${c.hue}) 88%, black))`,
                boxShadow: on ? `0 4px 0 color-mix(in srgb, rgb(${c.hue}) 55%, black), 0 0 0 5px rgb(${c.hue} / .28), 0 0 22px rgb(${c.hue} / .55), inset 0 2px 0 rgb(255 255 255 / .5)` : `0 4px 0 color-mix(in srgb, rgb(${c.hue}) 55%, black), inset 0 2px 0 rgb(255 255 255 / .45)`,
                opacity: on ? 1 : 0.92,
              }}
            >
              <span className="pointer-events-none absolute inset-x-3 top-[3px] h-[40%] rounded-full bg-gradient-to-b from-white/60 to-white/0" />
              <span className="relative">{c.label}</span>
            </button>
          );
        })}
      </div>

      {/* one leaf per calculator: click to jump to it */}
      {cats.map((c, i) => {
        const step = Math.min(30, 420 / Math.max(1, c.leaves.length));
        return c.leaves.map((l, k) => (
          <button
            key={`${c.key}-${l.id}`}
            type="button"
            title={l.title}
            aria-label={`Jump to ${l.title}`}
            onClick={() => onJump(l.id, l.cat)}
            className="toy-node absolute -translate-x-1/2 -translate-y-1/2 rounded-full"
            style={{
              ...pct(LEAF_X + k * step, ys[i]), width: "1.5%", aspectRatio: "1",
              background: `radial-gradient(circle at 32% 28%, #fff 0 14%, rgb(${l.hue}) 16% 100%)`,
              border: `2px solid color-mix(in srgb, rgb(${l.hue}) 55%, black)`, boxShadow: `0 2px 0 color-mix(in srgb, rgb(${l.hue}) 55%, black)`,
            }}
          />
        ));
      })}
    </div>
  );
}
