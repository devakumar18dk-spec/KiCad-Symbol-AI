"use client";

import { useEffect, useRef } from "react";
import { useTheme } from "@/lib/theme";

/**
 * Live PCB backdrop: parallel copper buses with 45-degree bends, vias, pads, a few IC footprints and
 * reference designators, with signal pulses running along the traces. Purely decorative (aria-hidden,
 * pointer-events none). The still board is painted once per resize/theme into an offscreen canvas; only
 * the pulses are redrawn each frame. With "reduce motion" on, only the still board is drawn.
 */

type Pt = { x: number; y: number };
interface Lane { pts: Pt[]; len: number[]; total: number }
interface Pulse { lane: Lane; pos: number; speed: number; tail: number; hue: 0 | 1 | 2 }

// Small seeded PRNG so the board looks the same on every load (and in screenshots).
function rng(seed: number) {
  let s = seed >>> 0;
  return () => { s = (s + 0x6d2b79f5) >>> 0; let t = s; t = Math.imul(t ^ (t >>> 15), t | 1); t ^= t + Math.imul(t ^ (t >>> 7), t | 61); return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
}

const GRID = 22;       // routing grid in CSS px
const PITCH = 11;      // spacing between lanes of a bus
const CHAMFER = 11;    // 45-degree corner cut

function chamfer(pts: Pt[]): Pt[] {
  if (pts.length < 3) return pts;
  const out: Pt[] = [pts[0]];
  for (let i = 1; i < pts.length - 1; i++) {
    const a = pts[i - 1], b = pts[i], c = pts[i + 1];
    const l1 = Math.hypot(b.x - a.x, b.y - a.y), l2 = Math.hypot(c.x - b.x, c.y - b.y);
    const d = Math.min(CHAMFER, l1 / 2, l2 / 2);
    out.push({ x: b.x + ((a.x - b.x) / l1) * d, y: b.y + ((a.y - b.y) / l1) * d });
    out.push({ x: b.x + ((c.x - b.x) / l2) * d, y: b.y + ((c.y - b.y) / l2) * d });
  }
  out.push(pts[pts.length - 1]);
  return out;
}

function makeLane(pts: Pt[]): Lane {
  const len = [0];
  for (let i = 1; i < pts.length; i++) len.push(len[i - 1] + Math.hypot(pts[i].x - pts[i - 1].x, pts[i].y - pts[i - 1].y));
  return { pts, len, total: len[len.length - 1] };
}

function pointAt(l: Lane, d: number): Pt {
  const t = Math.max(0, Math.min(l.total, d));
  let i = 1;
  while (i < l.len.length - 1 && l.len[i] < t) i++;
  const seg = l.len[i] - l.len[i - 1] || 1;
  const k = (t - l.len[i - 1]) / seg;
  return { x: l.pts[i - 1].x + (l.pts[i].x - l.pts[i - 1].x) * k, y: l.pts[i - 1].y + (l.pts[i].y - l.pts[i - 1].y) * k };
}

/** A bus: one orthogonal waypoint path, copied N times, each copy offset sideways by its lane index. */
function makeBus(rand: () => number, w: number, h: number): Lane[] {
  const lanes = 3 + Math.floor(rand() * 6);
  const snap = (v: number) => Math.round(v / GRID) * GRID;
  let x = snap(rand() * w), y = snap(rand() * h);
  let horiz = rand() < 0.5;
  const pts: Pt[] = [{ x, y }];
  const segs = 3 + Math.floor(rand() * 3);
  let dir = rand() < 0.5 ? 1 : -1;
  for (let i = 0; i < segs; i++) {
    const run = snap(110 + rand() * 340) * (i === 0 ? 1 : (rand() < 0.5 ? 1 : -1)) * (i === 0 ? dir : 1);
    if (horiz) x += run; else y += run;
    pts.push({ x, y });
    horiz = !horiz;
  }
  // drop zero-length or reversing segments so offsets stay sane
  const clean: Pt[] = [pts[0]];
  for (let i = 1; i < pts.length; i++) if (pts[i].x !== clean[clean.length - 1].x || pts[i].y !== clean[clean.length - 1].y) clean.push(pts[i]);
  if (clean.length < 2) return [];

  const out: Lane[] = [];
  const segDir = (i: number) => {
    const a = clean[i], b = clean[i + 1];
    const l = Math.hypot(b.x - a.x, b.y - a.y) || 1;
    return { dx: (b.x - a.x) / l, dy: (b.y - a.y) / l };
  };
  for (let k = 0; k < lanes; k++) {
    const off = (i: number) => { const d = segDir(i); return { x: -d.dy * k * PITCH, y: d.dx * k * PITCH }; };
    const lp: Pt[] = [];
    const o0 = off(0);
    lp.push({ x: clean[0].x + o0.x, y: clean[0].y + o0.y });
    for (let i = 1; i < clean.length - 1; i++) {
      const a = off(i - 1), b = off(i);
      lp.push({ x: clean[i].x + a.x + b.x, y: clean[i].y + a.y + b.y });
    }
    const oe = off(clean.length - 2);
    lp.push({ x: clean[clean.length - 1].x + oe.x, y: clean[clean.length - 1].y + oe.y });
    out.push(makeLane(chamfer(lp)));
  }
  return out;
}

function triplet(name: string, fallback: string): string {
  const v = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  return (v || fallback).replace(/\s+/g, " ");
}
const rgba = (t: string, a: number) => `rgb(${t} / ${a})`;

export default function PcbBackground() {
  const ref = useRef<HTMLCanvasElement>(null);
  const [theme] = useTheme();

  useEffect(() => {
    const canvas = ref.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const dark = theme === "dark";
    const copper = triplet("--ink-600", dark ? "58 66 77" : "168 177 188");
    const gold = triplet("--gold-500", "199 149 32");
    const accent = triplet("--accent-500", "201 80 27");
    const ok = triplet("--ok-500", "18 153 139");
    const mask = triplet("--ink-900", dark ? "16 19 23" : "226 231 236");
    const pulseCols = [gold, ok, accent];
    const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

    let w = 0, h = 0, dpr = 1, raf = 0, last = 0;
    let still: HTMLCanvasElement | null = null;
    let lanes: Lane[] = [];
    let pulses: Pulse[] = [];

    const build = () => {
      dpr = Math.min(window.devicePixelRatio || 1, 2);
      w = window.innerWidth; h = window.innerHeight;
      canvas.width = Math.round(w * dpr); canvas.height = Math.round(h * dpr);
      canvas.style.width = `${w}px`; canvas.style.height = `${h}px`;

      const rand = rng(20261211);
      lanes = [];
      const area = w * h;
      const buses = Math.max(10, Math.min(34, Math.round(area / 52000)));
      const busLanes: Lane[][] = [];
      for (let i = 0; i < buses; i++) { const b = makeBus(rand, w, h); if (b.length) { busLanes.push(b); lanes.push(...b); } }

      still = document.createElement("canvas");
      still.width = canvas.width; still.height = canvas.height;
      const s = still.getContext("2d")!;
      s.scale(dpr, dpr);
      s.lineCap = "round"; s.lineJoin = "round";

      // soft solder-mask vignette so the middle stays calm and the edges carry the board
      // 1) traces
      for (const bus of busLanes) {
        for (const l of bus) {
          s.strokeStyle = rgba(copper, dark ? 0.42 : 0.42);
          s.lineWidth = 2.6;
          s.beginPath(); l.pts.forEach((p, i) => (i ? s.lineTo(p.x, p.y) : s.moveTo(p.x, p.y))); s.stroke();
          // inner highlight, like a tinned trace
          s.strokeStyle = rgba(mask, dark ? 0.35 : 0.5);
          s.lineWidth = 1;
          s.beginPath(); l.pts.forEach((p, i) => (i ? s.lineTo(p.x, p.y) : s.moveTo(p.x, p.y))); s.stroke();
        }
      }
      // 2) pads at trace ends and vias part-way along
      for (const l of lanes) {
        for (const end of [l.pts[0], l.pts[l.pts.length - 1]]) {
          s.fillStyle = rgba(gold, dark ? 0.45 : 0.45);
          s.beginPath(); s.arc(end.x, end.y, 4.2, 0, Math.PI * 2); s.fill();
          s.fillStyle = rgba(mask, 1);
          s.beginPath(); s.arc(end.x, end.y, 1.7, 0, Math.PI * 2); s.fill();
        }
        if (rand() < 0.35) {
          const p = pointAt(l, l.total * (0.25 + rand() * 0.5));
          s.strokeStyle = rgba(gold, dark ? 0.6 : 0.65); s.lineWidth = 2.2;
          s.beginPath(); s.arc(p.x, p.y, 5.5, 0, Math.PI * 2); s.stroke();
          s.fillStyle = rgba(mask, 1);
          s.beginPath(); s.arc(p.x, p.y, 2.2, 0, Math.PI * 2); s.fill();
        }
      }
      // 3) a few IC footprints (SOIC / QFP) with pads and a reference designator
      const refs = ["U1", "U2", "U4", "U7", "IC3", "Q2"];
      const ics = Math.max(3, Math.min(7, Math.round(area / 330000)));
      for (let i = 0; i < ics; i++) {
        const quad = rand() < 0.5;
        const bw = quad ? 88 + Math.floor(rand() * 3) * 22 : 66 + Math.floor(rand() * 2) * 22;
        const bh = quad ? bw : 88 + Math.floor(rand() * 2) * 22;
        const x = Math.round((rand() * (w - bw - 80) + 40) / GRID) * GRID;
        const y = Math.round((rand() * (h - bh - 80) + 40) / GRID) * GRID;
        s.fillStyle = rgba(mask, 0.85);
        s.strokeStyle = rgba(copper, dark ? 0.9 : 0.9);
        s.lineWidth = 1.5;
        s.fillRect(x, y, bw, bh); s.strokeRect(x + 0.5, y + 0.5, bw, bh);
        // pin-1 mark
        s.fillStyle = rgba(gold, 0.8); s.beginPath(); s.arc(x + 9, y + 9, 3, 0, Math.PI * 2); s.fill();
        s.fillStyle = rgba(gold, dark ? 0.6 : 0.7);
        const nV = Math.floor(bh / 13), nH = quad ? Math.floor(bw / 13) : 0;
        for (let k = 0; k < nV; k++) { const py = y + 7 + k * 13; s.fillRect(x - 10, py, 10, 5); s.fillRect(x + bw, py, 10, 5); }
        for (let k = 0; k < nH; k++) { const px = x + 7 + k * 13; s.fillRect(px, y - 10, 5, 10); s.fillRect(px, y + bh, 5, 10); }
        s.fillStyle = rgba(copper, 0.95);
        s.font = "600 11px ui-monospace, 'IBM Plex Mono', monospace";
        s.fillText(refs[i % refs.length], x + bw / 2 - 8, y + bh / 2 + 4);
      }
      // 4) scattered reference designators beside traces
      s.font = "500 10px ui-monospace, 'IBM Plex Mono', monospace";
      s.fillStyle = rgba(copper, 0.9);
      const tags = ["R12", "C7", "L2", "D3", "R4", "C19", "TP1", "J2", "R33", "C3"];
      for (let i = 0; i < Math.min(tags.length, Math.round(area / 150000)); i++) {
        s.fillText(tags[i], rand() * (w - 40) + 8, rand() * (h - 20) + 12);
      }

      pulses = [];
      if (!reduce) {
        const n = Math.min(46, Math.round(lanes.length * 0.5));
        for (let i = 0; i < n; i++) {
          const lane = lanes[Math.floor(rand() * lanes.length)];
          pulses.push({ lane, pos: rand() * lane.total, speed: 50 + rand() * 110, tail: 36 + rand() * 48, hue: (Math.floor(rand() * 3) as 0 | 1 | 2) });
        }
      }
      paint(0);
    };

    const paint = (dt: number) => {
      ctx.setTransform(1, 0, 0, 1, 0, 0);
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      if (still) ctx.drawImage(still, 0, 0);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.lineCap = "round";
      for (const p of pulses) {
        p.pos += p.speed * dt;
        if (p.pos - p.tail > p.lane.total) { p.pos = -p.tail * 0.5; p.speed = 50 + Math.random() * 110; }
        const col = pulseCols[p.hue];
        const steps = 7;
        for (let k = 0; k < steps; k++) {
          const a = p.pos - (p.tail * k) / steps, b = p.pos - (p.tail * (k + 1)) / steps;
          if (a < 0 || b > p.lane.total) continue;
          const pa = pointAt(p.lane, a), pb = pointAt(p.lane, b);
          const fade = 1 - k / steps;
          ctx.strokeStyle = rgba(col, (dark ? 0.95 : 0.9) * fade);
          ctx.lineWidth = 2.6 * (0.5 + fade * 0.7);
          ctx.beginPath(); ctx.moveTo(pa.x, pa.y); ctx.lineTo(pb.x, pb.y); ctx.stroke();
        }
        if (p.pos >= 0 && p.pos <= p.lane.total) {
          const head = pointAt(p.lane, p.pos);
          ctx.fillStyle = rgba(col, 0.25); ctx.beginPath(); ctx.arc(head.x, head.y, 7, 0, Math.PI * 2); ctx.fill();
          ctx.fillStyle = rgba(col, 1); ctx.beginPath(); ctx.arc(head.x, head.y, 3, 0, Math.PI * 2); ctx.fill();
        }
      }
    };

    const loop = (t: number) => {
      const dt = last ? Math.min(0.05, (t - last) / 1000) : 0;
      last = t;
      paint(dt);
      raf = requestAnimationFrame(loop);
    };

    build();
    if (!reduce) raf = requestAnimationFrame(loop);

    let timer = 0;
    const onResize = () => { window.clearTimeout(timer); timer = window.setTimeout(() => { build(); }, 200); };
    window.addEventListener("resize", onResize);
    return () => { cancelAnimationFrame(raf); window.clearTimeout(timer); window.removeEventListener("resize", onResize); };
  }, [theme]);

  return <canvas ref={ref} aria-hidden="true" data-testid="pcb-background" className="pointer-events-none fixed inset-0 z-0" />;
}
