// Mirrors backend/app/services/symbol_generator.py EXACTLY (same spacing,
// margins, and ordering rules) so the live preview never "jumps" when the
// user clicks Save.
import type { Pin, PinSide, PinType, SymbolModel, UnitBody } from "./types";

const DEFAULT_SPACING = 2.54;
const DEFAULT_PIN_LENGTH = 2.54;
const MIN_BODY_WIDTH = 5.08;
const CHAR_WIDTH_ESTIMATE = 1.05;

function naturalSortKey(value: string): (string | number)[] {
  return value.split(/(\d+)/).filter((part) => part !== "")
    .map((part) => (/^\d+$/.test(part) ? parseInt(part, 10) : part.toLowerCase()));
}

function compareNatural(a: string, b: string): number {
  const ka = naturalSortKey(a);
  const kb = naturalSortKey(b);
  const len = Math.max(ka.length, kb.length);
  for (let i = 0; i < len; i++) {
    const x = ka[i];
    const y = kb[i];
    if (x === undefined) return -1;
    if (y === undefined) return 1;
    if (typeof x === "number" && typeof y === "number") {
      if (x !== y) return x - y;
    } else {
      const sx = String(x);
      const sy = String(y);
      if (sx !== sy) return sx < sy ? -1 : 1;
    }
  }
  return 0;
}

function assignOrders(pins: Pin[]): void {
  const sides: PinSide[] = ["left", "right", "top", "bottom"];
  for (const side of sides) {
    const sidePins = pins.filter((p) => p.side === side);
    const orders = sidePins.map((p) => p.order);
    const hasValidExplicitOrders = orders.length > 0 && new Set(orders).size === orders.length;
    if (hasValidExplicitOrders) {
      // close gaps (a pin was removed / moved to another unit) so no pin ends up outside the body
      const sorted = [...orders].sort((a, b) => a - b);
      if (sorted.some((o, i) => o !== i)) {
        [...sidePins].sort((a, b) => a.order - b.order).forEach((pin, index) => { pin.order = index; });
      }
      continue;
    }
    sidePins.sort((a, b) => compareNatural(a.number, b.number));
    sidePins.forEach((pin, index) => { pin.order = index; });
  }
}

function pinsBySide(pins: Pin[], side: PinSide): Pin[] {
  return pins.filter((p) => p.side === side).sort((a, b) => a.order - b.order);
}

// Round away float noise (e.g. -1.77e-15 for a pin that should sit at 0).
// Keep in sync with `_clean()` in backend/app/services/symbol_generator.py.
function clean(value: number): number {
  return Math.round(value * 1e4) / 1e4 + 0; // `+ 0` turns -0 into 0
}

function snapUp(value: number, grid: number): number {
  return clean(Math.ceil(value / grid) * grid);
}

// ---------------------------------------------------------------------------
// Smart grouping ("function" layout mode). Keep in sync with classify_pin /
// function_order in backend/app/services/symbol_generator.py (parity test).
// ---------------------------------------------------------------------------
const CLASS_POWER = 0, CLASS_GROUND = 1, CLASS_CONTROL = 2, CLASS_BUS = 3, CLASS_OTHER = 4, CLASS_NC = 5;
export const GROUP_LABELS: Record<number, string> = {
  0: "power", 1: "ground", 2: "control", 3: "bus", 4: "signals", 5: "no-connect",
};

const NC_RE = /^N\.?C\.?\d*$/;
const GROUND_RE = /^(?:A|D|P)?(?:GND|VSS|VEE)[A-Z]?\d*$/;
const POWER_RE = /^(?:A|D|P)?(?:VCC|VDD|VBAT|VBUS|VIN|VOUT|VREF|VPP)[A-Z]?\d*$/;
const CONTROL_RE = /^(?:CLK|CLOCK|XTAL|EXTAL|OSC|CS|CE|OE|WE|SHDN|STBY|BOOT)\d*$|^(?:RESET|RST|NRST|MCLR|EN|ENABLE|CSB|WP|HOLD|INT|IRQ)$/;
const BUS_RE = /^([A-Z]+)(\d+)$/;

function baseName(name: string): string {
  const trimmed = name.trim();
  const first = trimmed ? trimmed.toUpperCase().split(/[/\s,;|]+/)[0] : "";
  return first.replace(/^[~#{}]+|[~#{}]+$/g, "");
}

export function classifyPin(pin: Pin): [number, string] {
  const base = baseName(pin.name);
  if (pin.type === "not_connected" || NC_RE.test(base)) return [CLASS_NC, ""];
  if (GROUND_RE.test(base)) return [CLASS_GROUND, ""];
  const powerTypes: PinType[] = ["power_input", "power_output"];
  if (powerTypes.includes(pin.type) || POWER_RE.test(base)) return [CLASS_POWER, ""];
  if (CONTROL_RE.test(base)) return [CLASS_CONTROL, ""];
  const m = BUS_RE.exec(base);
  if (m) return [CLASS_BUS, m[1]];
  return [CLASS_OTHER, ""];
}

function busIndex(pin: Pin): number {
  const m = BUS_RE.exec(baseName(pin.name));
  return m ? parseInt(m[2], 10) : 0;
}

function cmpStr(a: string, b: string): number {
  return a === b ? 0 : a < b ? -1 : 1;
}

/** One side's pins in function order, each with its group id ("class|busPrefix"). */
function functionOrder(sidePins: Pin[]): { pin: Pin; group: string }[] {
  const cls = new Map<Pin, [number, string]>();
  const prefixCount = new Map<string, number>();
  for (const p of sidePins) {
    const c = classifyPin(p);
    cls.set(p, c);
    if (c[0] === CLASS_BUS) prefixCount.set(c[1], (prefixCount.get(c[1]) ?? 0) + 1);
  }
  for (const p of sidePins) {
    const c = cls.get(p)!;
    if (c[0] === CLASS_BUS && (prefixCount.get(c[1]) ?? 0) < 2) cls.set(p, [CLASS_OTHER, ""]);
  }
  const firstNumber = new Map<string, string>(); // bus prefix -> lowest pin number (natural order)
  for (const p of sidePins) {
    const [c, prefix] = cls.get(p)!;
    if (c === CLASS_BUS) {
      const cur = firstNumber.get(prefix);
      if (cur === undefined || compareNatural(p.number, cur) < 0) firstNumber.set(prefix, p.number);
    }
  }
  const sorted = [...sidePins].sort((a, b) => {
    const [ca, pa] = cls.get(a)!;
    const [cb, pb] = cls.get(b)!;
    if (ca !== cb) return ca - cb;
    if (ca === CLASS_BUS) {
      const f = compareNatural(firstNumber.get(pa)!, firstNumber.get(pb)!);
      if (f !== 0) return f;
      const pr = cmpStr(pa, pb);
      if (pr !== 0) return pr;
      const ia = busIndex(a) - busIndex(b);
      if (ia !== 0) return ia;
    }
    return compareNatural(a.number, b.number);
  });
  return sorted.map((pin) => {
    const [c, prefix] = cls.get(pin)!;
    return { pin, group: `${c}|${prefix}` };
  });
}

/** Function mode, one side: set contiguous `order`, record grid slots (with a blank slot
 *  between groups). Returns the number of slots used. */
function slotsForSide(sidePins: Pin[], slots: Map<Pin, number>): number {
  let slot = 0;
  let prev: string | null = null;
  functionOrder(sidePins).forEach(({ pin, group }, index) => {
    if (prev !== null && group !== prev) slot += 1;
    pin.order = index;
    slots.set(pin, slot);
    slot += 1;
    prev = group;
  });
  return slot;
}

function placeVerticalSide(pins: Pin[], halfW: number, halfH: number, spacing: number, pointingX: 1 | -1, slots: Map<Pin, number>): void {
  if (pins.length === 0) return;
  const topY = halfH - spacing;
  for (const pin of pins) {
    pin.side = pointingX < 0 ? "left" : "right";
    pin.length = DEFAULT_PIN_LENGTH;
    pin.y = clean(topY - (slots.get(pin) ?? pin.order) * spacing);
    pin.x = clean(pointingX * (halfW + pin.length));
  }
}

function placeHorizontalSide(pins: Pin[], halfW: number, halfH: number, spacing: number, pointingY: 1 | -1, slots: Map<Pin, number>): void {
  if (pins.length === 0) return;
  // Centre the group on the body. Keep in sync with `_place_horizontal_side` in symbol_generator.py.
  const used = pins.map((p) => slots.get(p) ?? p.order);
  const centre = Math.floor((Math.min(...used) + Math.max(...used)) / 2 + 0.5);
  for (const pin of pins) {
    pin.side = pointingY > 0 ? "top" : "bottom";
    pin.length = DEFAULT_PIN_LENGTH;
    pin.x = clean(((slots.get(pin) ?? pin.order) - centre) * spacing);
    pin.y = clean(pointingY * (halfH + pin.length));
  }
}

/** Renumber units to 1..N (keeping their relative order), in place. Returns [1..N].
 *  Keep in sync with `_normalize_units` in symbol_generator.py. */
function normalizeUnits(pins: Pin[]): number[] {
  const used = [...new Set(pins.map((p) => Math.max(1, p.unit ?? 1)))].sort((a, b) => a - b);
  if (used.length === 0) used.push(1);
  const remap = new Map(used.map((u, i) => [u, i + 1] as [number, number]));
  for (const p of pins) p.unit = remap.get(Math.max(1, p.unit ?? 1))!;
  return used.map((_, i) => i + 1);
}

/** `resetOrder`: in "number" mode, forget existing pin order and re-sort every side by pin number
 *  (use when switching back from "function").
 *  Every unit is laid out independently around its own origin; `units` gets one body per unit and
 *  body_width/body_height mirror unit 1. */
export function layoutSymbol(symbol: SymbolModel, spacing: number = DEFAULT_SPACING, resetOrder: boolean = false): SymbolModel {
  const pins = symbol.pins.map((p) => ({ ...p }));
  const unitNumbers = normalizeUnits(pins);
  const units: UnitBody[] = unitNumbers.map((unit) => {
    const [width, height] = layoutUnit(pins.filter((p) => p.unit === unit), symbol.layout_mode, spacing, resetOrder);
    return { unit, width, height };
  });
  return { ...symbol, pins, units, body_width: units[0].width, body_height: units[0].height };
}

function layoutUnit(pins: Pin[], layoutMode: SymbolModel["layout_mode"], spacing: number, resetOrder: boolean): [number, number] {
  if (pins.length === 0) return [MIN_BODY_WIDTH, spacing * 2];

  const functionMode = layoutMode === "function";
  if (resetOrder && !functionMode) for (const p of pins) p.order = 0;
  assignOrders(pins);

  const slots = new Map<Pin, number>();
  const slotCount: Record<PinSide, number> = { left: 0, right: 0, top: 0, bottom: 0 };
  if (functionMode) {
    for (const side of ["left", "right", "top", "bottom"] as PinSide[]) {
      slotCount[side] = slotsForSide(pins.filter((p) => p.side === side), slots);
    }
  }

  const left = pinsBySide(pins, "left");
  const right = pinsBySide(pins, "right");
  const top = pinsBySide(pins, "top");
  const bottom = pinsBySide(pins, "bottom");

  const verticalSlots = functionMode ? Math.max(slotCount.left, slotCount.right, 1) : Math.max(left.length, right.length, 1);
  const horizontalSlots = functionMode ? Math.max(slotCount.top, slotCount.bottom, 1) : Math.max(top.length, bottom.length, 1);

  let bodyHeight = (verticalSlots - 1) * spacing + 2 * spacing;
  let bodyWidth = (horizontalSlots - 1) * spacing + 2 * spacing;

  const longestLeftName = left.reduce((max, p) => Math.max(max, p.name.length), 0);
  const longestRightName = right.reduce((max, p) => Math.max(max, p.name.length), 0);
  const nameDrivenWidth = (longestLeftName + longestRightName) * CHAR_WIDTH_ESTIMATE + spacing;
  bodyWidth = Math.max(bodyWidth, nameDrivenWidth, MIN_BODY_WIDTH);

  // Two grid steps so every pin end lands on the 100 mil grid (KLC S4.1). Keep in sync with symbol_generator.py.
  bodyWidth = snapUp(bodyWidth, 2 * spacing);
  bodyHeight = snapUp(bodyHeight, 2 * spacing);

  const halfW = bodyWidth / 2;
  const halfH = bodyHeight / 2;

  placeVerticalSide(left, halfW, halfH, spacing, -1, slots);
  placeVerticalSide(right, halfW, halfH, spacing, 1, slots);
  placeHorizontalSide(top, halfW, halfH, spacing, 1, slots);
  placeHorizontalSide(bottom, halfW, halfH, spacing, -1, slots);
  return [bodyWidth, bodyHeight];
}
