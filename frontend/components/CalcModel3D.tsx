"use client";

import { useEffect, useRef, useState } from "react";
import { attachView, makeRig, VIEW_H, VIEW_W, type Out, type Rig, type Vals } from "@/lib/calc3d";

/**
 * Live 3D model for one calculator. Follows the card's inputs while you type, and reacts
 * (bounce, flash, pass/warn/fail colour) each time a new result arrives. Drag to turn it.
 */
export function CalcModel3D({ id, values, outs, hue, resultKey }: { id: string; values: Vals; outs: Out[] | null; hue: number; resultKey: number }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const rig = useRef<Rig | null>(null);
  const view = useRef<ReturnType<typeof attachView>>(null);
  const lastKey = useRef(0);
  const drag = useRef<{ x: number; y: number } | null>(null);
  const [ok, setOk] = useState(true);

  useEffect(() => {
    const c = canvas.current; if (!c) return;
    const r = makeRig(id, hue); if (!r) { setOk(false); return; }
    const v = attachView(c, r); if (!v) { r.dispose(); setOk(false); return; }
    rig.current = r; view.current = v; (c as unknown as { __rig?: Rig }).__rig = r; r.set(values, outs, false); r.settle();
    const io = new IntersectionObserver(([e]) => v.setVisible(e.isIntersecting), { rootMargin: "80px" }); io.observe(c);
    return () => { io.disconnect(); v.detach(); rig.current = null; view.current = null; };
    // build once per card
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id, hue]);

  useEffect(() => {
    const r = rig.current; if (!r) return;
    const fresh = resultKey !== lastKey.current; lastKey.current = resultKey;
    r.set(values, outs, fresh); view.current?.dirty();
  }, [values, outs, resultKey]);

  if (!ok) return null;
  return (
    <div className="relative overflow-hidden rounded-2xl border-2" style={{ borderColor: "color-mix(in srgb, rgb(var(--h)) 45%, rgb(var(--ink-600)))", background: "radial-gradient(120% 90% at 50% 20%, color-mix(in srgb, rgb(var(--h)) 22%, rgb(var(--ink-950))), rgb(var(--ink-950)))" }}>
      <canvas
        ref={canvas} width={VIEW_W} height={VIEW_H} data-testid={`calc-${id}-model`} aria-label={`Live 3D model for the ${id} calculator. Drag to rotate.`} role="img"
        className="block h-auto w-full cursor-grab touch-none active:cursor-grabbing"
        onPointerDown={(e) => { drag.current = { x: e.clientX, y: e.clientY }; (e.target as HTMLElement).setPointerCapture(e.pointerId); }}
        onPointerMove={(e) => { const d = drag.current, r = rig.current; if (!d || !r) return; r.yaw += (e.clientX - d.x) * 0.012; r.pitch += (e.clientY - d.y) * 0.006; drag.current = { x: e.clientX, y: e.clientY }; view.current?.dirty(); }}
        onPointerUp={() => { drag.current = null; }}
      />
      <span className="pointer-events-none absolute bottom-1.5 right-2.5 rounded-full bg-black/25 px-2 py-0.5 text-[10px] font-semibold text-white/80">live 3D · drag to turn</span>
    </div>
  );
}
