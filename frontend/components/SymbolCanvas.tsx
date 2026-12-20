"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { Stage, Layer, Rect, Line, Text, Circle } from "react-konva";
import type { Pin, SymbolModel } from "@/lib/types";
import { useCanvasColors, type CanvasColors } from "@/lib/theme";
import { confidenceHex } from "@/lib/utils";

const SCALE = 14;
const PADDING = 56;

interface SymbolCanvasProps {
  symbol: SymbolModel;
  selectedPinNumber?: string | null;
  onSelectPin?: (pinNumber: string | null) => void;
}

interface Transform {
  toPx: (mmX: number, mmY: number) => { x: number; y: number };
  width: number;
  height: number;
  halfW: number;
  halfH: number;
}

function buildTransform(symbol: SymbolModel): Transform {
  const halfW = symbol.body_width / 2;
  const halfH = symbol.body_height / 2;
  const xs = [-halfW, halfW, ...symbol.pins.map((p) => p.x)];
  const ys = [-halfH, halfH, ...symbol.pins.map((p) => p.y)];
  const minX = Math.min(...xs, 0);
  const maxX = Math.max(...xs, 0);
  const minY = Math.min(...ys, 0);
  const maxY = Math.max(...ys, 0);

  const width = (maxX - minX) * SCALE + PADDING * 2;
  const height = (maxY - minY) * SCALE + PADDING * 2;

  const toPx = (mmX: number, mmY: number) => ({
    x: PADDING + (mmX - minX) * SCALE,
    y: PADDING + (maxY - mmY) * SCALE,
  });

  return { toPx, width, height, halfW, halfH };
}

/** Konva draws on a canvas, which cannot resolve CSS variables: read the real family name next/font generated. */
function useMonoFamily(): string {
  const [family, setFamily] = useState("ui-monospace, monospace");
  useEffect(() => {
    const v = getComputedStyle(document.documentElement).getPropertyValue("--font-plex-mono").trim();
    if (v) setFamily(`${v}, ui-monospace, monospace`);
  }, []);
  return family;
}

function GridDots({ x0, y0, x1, y1, color }: { x0: number; y0: number; x1: number; y1: number; color: string }) {
  const step = 2.54 * SCALE;
  const dots: JSX.Element[] = [];
  let key = 0;
  const startX = Math.floor(x0 / step) * step;
  const startY = Math.floor(y0 / step) * step;
  for (let x = startX; x < x1; x += step) {
    for (let y = startY; y < y1; y += step) {
      dots.push(<Circle key={key++} x={x} y={y} radius={0.8} fill={color} />);
    }
  }
  return <>{dots}</>;
}

function PinGlyph({
  pin, transform, selected, onSelect, font, C,
}: {
  pin: Pin; transform: Transform; selected: boolean; onSelect?: (n: string | null) => void; font: string; C: CanvasColors;
}) {
  const { halfW, halfH, toPx } = transform;
  const isHorizontalPin = pin.side === "left" || pin.side === "right";
  const bodyEnd = isHorizontalPin
    ? { x: pin.side === "left" ? -halfW : halfW, y: pin.y }
    : { x: pin.x, y: pin.side === "top" ? halfH : -halfH };

  const tipPx = toPx(pin.x, pin.y);
  const bodyPx = toPx(bodyEnd.x, bodyEnd.y);
  const color = selected ? C.sel : confidenceHex(pin.confidence, C);

  // Pin name sits just inside the body; the number sits beside the pin line, never on top of it.
  const nameX = isHorizontalPin ? bodyPx.x + (pin.side === "left" ? 6 : -6) : bodyPx.x;
  const nameY = isHorizontalPin ? bodyPx.y - 10 : pin.side === "top" ? bodyPx.y + 8 : bodyPx.y - 22;
  const numberAnchor = isHorizontalPin
    ? { x: (tipPx.x + bodyPx.x) / 2, y: (tipPx.y + bodyPx.y) / 2 - 14 }
    : { x: (tipPx.x + bodyPx.x) / 2 + 14, y: (tipPx.y + bodyPx.y) / 2 - 6 };

  const nameAlign = pin.side === "left" ? "left" : pin.side === "right" ? "right" : "center";
  const nameOffsetX = pin.side === "right" ? -90 : 0;
  const pick = () => onSelect?.(selected ? null : pin.number);

  return (
    <>
      {selected && (
        <Circle x={tipPx.x} y={tipPx.y} radius={9} fill={C.sel} opacity={0.18} listening={false} />
      )}
      <Line points={[tipPx.x, tipPx.y, bodyPx.x, bodyPx.y]} stroke={color} strokeWidth={selected ? 2.6 : 1.6} onClick={pick} onTap={pick} hitStrokeWidth={14} listening={!!onSelect} />
      <Circle x={tipPx.x} y={tipPx.y} radius={selected ? 4 : 3} fill={color} onClick={pick} onTap={pick} listening={!!onSelect} />
      <Text
        text={pin.number} x={numberAnchor.x - 40} y={numberAnchor.y - 12} width={80} align="center"
        fontFamily={font} fontSize={11} fill={C.pinNo} listening={false}
      />
      {isHorizontalPin ? (
        <Text
          text={pin.name || "?"}
          x={nameAlign === "right" ? nameX + nameOffsetX : nameX} y={nameY}
          width={90} align={nameAlign as "left" | "right"}
          fontFamily={font} fontSize={12} fontStyle={selected ? "bold" : "normal"}
          fill={selected ? C.sel : C.pinName} listening={false}
        />
      ) : (
        // top/bottom pins: name written vertically inside the body, as KiCad does
        <Text
          text={pin.name || "?"} rotation={-90}
          x={bodyPx.x - 6} y={pin.side === "top" ? bodyPx.y + 8 + 90 : bodyPx.y - 8}
          width={90} align={pin.side === "top" ? "right" : "left"}
          fontFamily={font} fontSize={12} fontStyle={selected ? "bold" : "normal"}
          fill={selected ? C.sel : C.pinName} listening={false}
        />
      )}
    </>
  );
}

/** Draws the symbol scaled to fill whatever box it is placed in (never magnified past 1.9x). */
export default function SymbolCanvas({ symbol, selectedPinNumber, onSelectPin }: SymbolCanvasProps) {
  const transform = useMemo(() => buildTransform(symbol), [symbol]);
  const { toPx, halfW, halfH, width, height } = transform;
  const font = useMonoFamily();
  const C = useCanvasColors();
  const box = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState({ w: 640, h: 360 });

  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const measure = () => setSize({ w: Math.max(200, el.clientWidth), h: Math.max(160, el.clientHeight) });
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const fit = Math.min(size.w / width, size.h / height, 1.9);
  const ox = (size.w - width * fit) / 2;
  const oy = (size.h - height * fit) / 2;

  const topLeft = toPx(-halfW, halfH);
  const bodyWidthPx = halfW * 2 * SCALE;
  const bodyHeightPx = halfH * 2 * SCALE;
  const refPos = toPx(0, halfH);
  const valuePos = toPx(0, -halfH);

  return (
    <div ref={box} className="h-full min-h-[200px] w-full overflow-hidden rounded-md" style={{ background: C.bg }} data-testid="symbol-canvas">
      <Stage width={size.w} height={size.h}>
        <Layer scaleX={fit} scaleY={fit} x={ox} y={oy}>
          <Rect x={-ox / fit} y={-oy / fit} width={size.w / fit} height={size.h / fit} fill={C.bg} listening={false} />
          <GridDots x0={-ox / fit} y0={-oy / fit} x1={(size.w - ox) / fit} y1={(size.h - oy) / fit} color={C.dot} />
          <Rect x={topLeft.x} y={topLeft.y} width={bodyWidthPx} height={bodyHeightPx} stroke={C.bodyLine} strokeWidth={1.8} fill={C.body} listening={false} />
          <Text
            text={`${symbol.reference || "U"}?`} x={topLeft.x} y={refPos.y - 22} width={120} align="left"
            fontFamily={font} fontStyle="600" fontSize={13} fill={C.ref} listening={false}
          />
          <Text
            text={symbol.component || "?"} x={topLeft.x} y={valuePos.y + 8} width={160} align="left"
            fontFamily={font} fontSize={12} fill={C.value} listening={false}
          />
          {symbol.pins.map((pin) => (
            <PinGlyph key={`${pin.number}-${pin.side}-${pin.order}`} pin={pin} transform={transform} selected={selectedPinNumber === pin.number} onSelect={onSelectPin} font={font} C={C} />
          ))}
        </Layer>
      </Stage>
    </div>
  );
}
