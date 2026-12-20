/**
 * Live 3D models for the calculators. One small scene per calculator; every scene reads the card's
 * current inputs (so it changes while you type) and the calculation result (so it reacts, flashes and
 * changes colour when you press Calculate). The shapes are illustrations scaled from the real numbers,
 * not CAD-accurate drawings.
 *
 * All scenes share ONE WebGL renderer: each visible card gets a plain 2D canvas that the hub copies the
 * rendered frame into. That avoids the browser's limit on simultaneous WebGL contexts.
 */
import * as THREE from "three";

export type Vals = Record<string, number | string>;
export interface Out { label: string; value: number | string; unit: string; status?: "pass" | "warn" | "fail" | null }

export const VIEW_W = 640;
export const VIEW_H = 360;

const clamp = (x: number, a: number, b: number) => Math.min(b, Math.max(a, x));
const nrm = (x: number, a: number, b: number) => clamp((x - a) / (b - a), 0, 1);
const lg = (x: number) => Math.log10(Math.max(x, 1e-12));
const mix = (a: number, b: number, k: number) => a + (b - a) * k;
const num = (v: Vals, k: string, d = 0) => { const x = Number(v[k]); return Number.isFinite(x) ? x : d; };
const str = (v: Vals, k: string, d = "") => (v[k] === undefined ? d : String(v[k]));
const outN = (o: Out[] | null, i: number, d: number) => { const n = Number(o?.[i]?.value); return o && Number.isFinite(n) ? n : d; };

const COL = { pass: 0x14c8a8, warn: 0xf0b030, fail: 0xf0524a, gold: 0xe8b030, copper: 0xb87333, board: 0x1f8a5b, mask: 0x2ea36b, dark: 0x1b1f2a, white: 0xffffff };

function M(color: number, o: Partial<THREE.MeshPhysicalMaterialParameters> = {}) {
  return new THREE.MeshPhysicalMaterial({ color, roughness: 0.3, metalness: 0.05, clearcoat: 1, clearcoatRoughness: 0.12, ...o });
}
const box = (m: THREE.Material) => new THREE.Mesh(new THREE.BoxGeometry(1, 1, 1), m);
const cyl = (m: THREE.Material, seg = 40, open = false) => new THREE.Mesh(new THREE.CylinderGeometry(1, 1, 1, seg, 1, open), m);
const ball = (m: THREE.Material, r = 1) => new THREE.Mesh(new THREE.SphereGeometry(r, 20, 14), m);

/** Small helper: a pool of glowing dots that models move along paths. */
function dots(rig: Rig, n: number, color: number, size = 0.06): THREE.Mesh[] {
  const mat = M(color, { emissive: color, emissiveIntensity: 1.2, clearcoat: 0 });
  const out: THREE.Mesh[] = [];
  for (let i = 0; i < n; i++) { const m = ball(mat, size); rig.root.add(m); out.push(m); }
  return out;
}

export class Rig {
  scene = new THREE.Scene();
  camera = new THREE.PerspectiveCamera(34, VIEW_W / VIEW_H, 0.1, 60);
  root = new THREE.Group();
  v: Vals = {};
  o: Out[] | null = null;
  status: "pass" | "warn" | "fail" | null = null;
  flash = 0;
  t = 0;
  yaw = 0;
  dist = 7.6;
  lookY = 0.7;
  pitch = 0;
  private tw: Record<string, number> = {};
  private tg: Record<string, number> = {};
  onSet: (r: Rig) => void = () => {};
  onTick: (r: Rig, dt: number) => void = () => {};
  /** materials that take the pass/warn/fail colour after a calculation */
  glowMats: THREE.MeshPhysicalMaterial[] = [];

  constructor(public hue: number) {
    this.scene.add(new THREE.HemisphereLight(0xffffff, 0x8890a8, 1.0));
    const sun = new THREE.DirectionalLight(0xffffff, 2.2); sun.position.set(4, 7, 5); this.scene.add(sun);
    const rim = new THREE.DirectionalLight(hue, 1.2); rim.position.set(-5, 3, -4); this.scene.add(rim);
    // round bench the model stands on
    const bench = cyl(M(0x10162a, { transparent: true, opacity: 0.8, clearcoat: 0.4 }), 64); bench.scale.set(3.5, 0.06, 3.5); bench.position.y = -0.03; this.scene.add(bench);
    const ring = new THREE.Mesh(new THREE.TorusGeometry(3.5, 0.03, 8, 96), M(hue, { emissive: hue, emissiveIntensity: 0.8, clearcoat: 0 })); ring.rotation.x = Math.PI / 2; this.scene.add(ring);
    this.scene.add(this.root);
  }

  goal(k: string, x: number) { this.tg[k] = x; if (!(k in this.tw)) this.tw[k] = x; }
  g(k: string) { return this.tw[k] ?? 0; }
  /** target value a parameter is easing towards (used by tests) */
  goalOf(k: string) { return this.tg[k]; }
  settle() { for (const k in this.tg) this.tw[k] = this.tg[k]; }

  statusColor(): number { return this.status ? COL[this.status] : this.hue; }

  set(v: Vals, o: Out[] | null, fresh: boolean) {
    this.v = v; this.o = o;
    this.status = o ? (o.some((x) => x.status === "fail") ? "fail" : o.some((x) => x.status === "warn") ? "warn" : o.some((x) => x.status === "pass") ? "pass" : null) : null;
    if (fresh && o) this.flash = 1;
    this.onSet(this);
  }

  tick(dt: number) {
    this.t += dt;
    const k = 1 - Math.exp(-dt * 7);
    for (const key in this.tg) this.tw[key] += (this.tg[key] - this.tw[key]) * k;
    this.flash *= Math.exp(-dt * 2.2);
    const bounce = 1 + 0.1 * this.flash * Math.sin(this.t * 16);
    this.root.scale.setScalar(bounce);
    this.root.position.y = 0.45 * this.flash * Math.abs(Math.sin(this.t * 9));
    const sc = new THREE.Color(this.statusColor());
    for (const m of this.glowMats) { m.emissive.copy(sc); m.emissiveIntensity = (this.status ? 0.22 : 0.05) + this.flash * 1.4; }
    const a = 0.65 + this.yaw + Math.sin(this.t * 0.35) * 0.3;
    const p = clamp(0.38 + this.pitch, 0.08, 1.2);
    const R = this.dist;
    this.camera.position.set(Math.sin(a) * Math.cos(p) * R, Math.sin(p) * R + 0.4, Math.cos(a) * Math.cos(p) * R);
    this.camera.lookAt(0, this.lookY, 0);
    this.onTick(this, dt);
  }

  dispose() {
    this.scene.traverse((o) => {
      const m = o as THREE.Mesh;
      if (m.geometry) m.geometry.dispose();
      const mat = m.material as THREE.Material | THREE.Material[] | undefined;
      if (Array.isArray(mat)) mat.forEach((x) => x.dispose()); else mat?.dispose();
    });
  }
}

/* ------------------------------------------------------------------ models */

type Builder = (r: Rig) => void;

const microstrip: Builder = (r) => {
  r.dist = 7.6; r.lookY = 0.4;
  const gnd = box(M(COL.copper, { metalness: 0.7, roughness: 0.35 })); const die = box(M(COL.mask, { transparent: true, opacity: 0.8 }));
  const trM = M(COL.gold, { metalness: 0.6, roughness: 0.25 }); const tr = box(trM); r.root.add(gnd, die, tr);
  const L = 3.8; const field = dots(r, 12, 0x7fd8ff, 0.05); const pulse = ball(M(0xffffff, { emissive: 0xffffff, emissiveIntensity: 1.5, clearcoat: 0 }), 0.12); r.root.add(pulse);
  r.onSet = () => { r.goal("w", 0.3 + 1.6 * nrm(num(r.v, "w", 0.35), 0.05, 1.2)); r.goal("h", 0.2 + 0.9 * nrm(num(r.v, "h", 0.2), 0.05, 0.8)); r.goal("t", 0.05 + 0.22 * nrm(num(r.v, "t", 0.035), 0.0175, 0.1)); r.goal("er", nrm(num(r.v, "er", 4.5), 1, 10)); };
  r.onSet(r);
  r.onTick = (rr) => {
    const w = rr.g("w"), h = rr.g("h"), t = rr.g("t");
    gnd.scale.set(3.6, 0.1, L); gnd.position.y = 0.05; die.scale.set(3.6, h, L); die.position.y = 0.1 + h / 2; tr.scale.set(w, t, L); tr.position.y = 0.1 + h + t / 2;
    (die.material as THREE.MeshPhysicalMaterial).color.setHex(COL.mask).lerp(new THREE.Color(0x1b7a8a), rr.g("er"));
    const top = 0.1 + h + t;
    field.forEach((d, i) => { const s = (rr.t * 0.5 + i / field.length) % 1; const side = i % 2 ? -1 : 1; d.position.set(side * (w / 2 + 0.55 * Math.sin(Math.PI * s)), top - (top - 0.1) * s, ((i * 0.37) % 1) * (L - 0.6) - (L - 0.6) / 2); });
    const delay = outN(rr.o, 2, 5.6); const sp = clamp(1.6 * (5.6 / Math.max(delay, 1)), 0.5, 3.5);
    pulse.position.set(0, top + 0.1, ((rr.t * sp) % L) - L / 2);
  };
  r.glowMats.push(trM);
};

function toDbm(v: Vals): number {
  const x = num(v, "value", 0), u = str(v, "unit", "dbm"), z = Math.max(num(v, "z", 50), 1e-6);
  if (u === "dbm") return x;
  if (u === "w") return 10 * lg(Math.max(x, 1e-12) * 1000);
  if (u === "mw") return 10 * lg(Math.max(x, 1e-12));
  return 10 * lg(((x * x) / z) * 1000);
}
const power: Builder = (r) => {
  r.dist = 8.6; r.lookY = 1.3;
  const bodyM = M(COL.gold, { emissive: COL.gold, emissiveIntensity: 0.3 }); const tower = cyl(bodyM); r.root.add(tower);
  const orb = ball(M(0xffffff, { emissive: 0xffd36a, emissiveIntensity: 1.4, clearcoat: 0 }), 0.3); r.root.add(orb);
  const rings: THREE.Mesh[] = []; for (let i = 0; i < 4; i++) { const m = new THREE.Mesh(new THREE.TorusGeometry(1, 0.025, 8, 64), new THREE.MeshBasicMaterial({ color: 0xffd36a, transparent: true })); m.rotation.x = Math.PI / 2; r.root.add(m); rings.push(m); }
  const N = 80; const pos = new Float32Array(N * 3); const geo = new THREE.BufferGeometry(); geo.setAttribute("position", new THREE.BufferAttribute(pos, 3));
  const wave = new THREE.Line(geo, new THREE.LineBasicMaterial({ color: 0x7fd8ff })); r.root.add(wave);
  r.onSet = () => { const dbm = r.o ? outN(r.o, 2, toDbm(r.v)) : toDbm(r.v); r.goal("lvl", nrm(dbm, -30, 50)); const z = Math.max(num(r.v, "z", 50), 1); const vpp = 2.828 * Math.sqrt(Math.pow(10, dbm / 10) / 1000 * z); r.goal("amp", 0.12 + 0.75 * nrm(lg(vpp), -2, 2)); };
  r.onSet(r);
  r.onTick = (rr) => {
    const l = rr.g("lvl"); const h = 0.35 + 2.4 * l; tower.scale.set(0.35, h, 0.35); tower.position.y = h / 2; orb.position.y = h + 0.3; orb.scale.setScalar(0.7 + 0.9 * l + 0.1 * Math.sin(rr.t * 6));
    rings.forEach((m, i) => { const s = (rr.t * (0.25 + 0.6 * l) + i / rings.length) % 1; m.position.y = h + 0.3; m.scale.set(0.5 + s * 2.6, 0.5 + s * 2.6, 1); (m.material as THREE.MeshBasicMaterial).opacity = (1 - s) * (0.3 + 0.6 * l); });
    const a = rr.g("amp"); const arr = geo.attributes.position as THREE.BufferAttribute;
    for (let i = 0; i < N; i++) { const x = (i / (N - 1)) * 4 - 2; arr.setXYZ(i, x, 0.2 + a * Math.sin(x * 4 - rr.t * 5), 1.6); } arr.needsUpdate = true;
  };
  r.glowMats.push(bodyM);
};

const RHO: Record<string, number> = { copper: 1.68e-8, silver: 1.59e-8, aluminum: 2.82e-8, gold: 2.44e-8 };
function skinDepthUm(v: Vals): number {
  const f = num(v, "f", 1) * ({ khz: 1e3, mhz: 1e6, ghz: 1e9 } as Record<string, number>)[str(v, "f_unit", "mhz")];
  return Math.sqrt((RHO[str(v, "material", "copper")] ?? 1.68e-8) / (Math.PI * Math.max(f, 1) * 4e-7 * Math.PI * Math.max(num(v, "mur", 1), 1e-3))) * 1e6;
}
const skin: Builder = (r) => {
  r.dist = 8; r.lookY = 1.2;
  const R = 1.1, Lw = 3.4;
  const shellM = M(0xff8a3d, { transparent: true, opacity: 0.55, emissive: 0xff5a1f, emissiveIntensity: 0.4 }); const shell = cyl(shellM, 56); shell.rotation.z = Math.PI / 2; shell.scale.set(R, Lw, R);
  const coreM = M(0x6b4a3a, { metalness: 0.5 }); const core = cyl(coreM, 56); core.rotation.z = Math.PI / 2; r.root.add(shell, core); r.root.position.y = 1.2;
  const sp = dots(r, 30, 0xfff1b0, 0.045); const ang = sp.map(() => Math.random() * Math.PI * 2); const off = sp.map(() => Math.random());
  r.onSet = () => { const d = r.o ? outN(r.o, 0, skinDepthUm(r.v)) : skinDepthUm(r.v); r.goal("frac", clamp(d / 500, 0.05, 1)); r.goal("spd", 0.3 + 1.6 * nrm(lg(Math.max(num(r.v, "f", 1), 1e-3) * ({ khz: 1e3, mhz: 1e6, ghz: 1e9 } as Record<string, number>)[str(r.v, "f_unit", "mhz")]), 3, 10)); };
  r.onSet(r);
  r.onTick = (rr) => {
    const f = rr.g("frac"); const rc = R * (1 - f); core.scale.set(Math.max(rc, 0.02), Lw + 0.02, Math.max(rc, 0.02));
    sp.forEach((d, i) => { const rad = R * (1 - f / 2); const x = ((rr.t * rr.g("spd") + off[i]) % 1) * Lw - Lw / 2; d.position.set(x, Math.sin(ang[i]) * rad, Math.cos(ang[i]) * rad); });
  };
  r.glowMats.push(shellM);
};

const lcm: Builder = (r) => {
  r.dist = 8.4; r.lookY = 0.9;
  const coilM = M(COL.copper, { metalness: 0.7, roughness: 0.3 });
  const pts: THREE.Vector3[] = []; for (let i = 0; i <= 160; i++) { const a = (i / 160) * Math.PI * 2 * 6; pts.push(new THREE.Vector3((i / 160) * 2 - 1, Math.sin(a) * 0.55, Math.cos(a) * 0.55)); }
  const coil = new THREE.Mesh(new THREE.TubeGeometry(new THREE.CatmullRomCurve3(pts), 220, 0.07, 10), coilM); const cg = new THREE.Group(); cg.add(coil); cg.position.set(-1.45, 0.9, 0); r.root.add(cg);
  const plM = M(0x9fb4d4, { metalness: 0.6 }); const p1 = box(plM), p2 = box(plM); r.root.add(p1, p2);
  const wire = M(0xc7ccd6, { metalness: 0.8 }); const w1 = box(wire), w2 = box(wire); r.root.add(w1, w2);
  const orbM = M(0xffffff, { emissive: 0xffd36a, emissiveIntensity: 1.6, clearcoat: 0 }); const orb = ball(orbM, 0.16); r.root.add(orb);
  let ph = 0;
  r.onSet = () => { const L = num(r.v, "l", 1000) * 1e-6, C = num(r.v, "c", 10) * 1e-9; const f = 1 / (2 * Math.PI * Math.sqrt(Math.max(L * C, 1e-18))); r.goal("len", 0.6 + 0.8 * nrm(lg(num(r.v, "l", 1000)), -1, 4)); r.goal("cap", 0.6 + 0.9 * nrm(lg(num(r.v, "c", 10)), -1, 4)); r.goal("w", 1.4 + 4.2 * nrm(lg(f), 2, 8)); };
  r.onSet(r);
  r.onTick = (rr, dt) => {
    cg.scale.set(rr.g("len"), 1, 1); const c = rr.g("cap"); const gap = 0.5; p1.scale.set(0.06, c, c); p2.scale.set(0.06, c, c); p1.position.set(1.7 - gap / 2, 0.9, 0); p2.position.set(1.7 + gap / 2, 0.9, 0);
    w1.scale.set(3.2, 0.04, 0.04); w1.position.set(0.15, 1.6, 0); w2.scale.set(3.2, 0.04, 0.04); w2.position.set(0.15, 0.2, 0);
    ph += dt * rr.g("w"); const s = Math.sin(ph); orb.position.set(mix(-1.45, 1.7, 0.5 + 0.5 * s), Math.cos(ph) > 0 ? 1.6 : 0.2, 0);
    coilM.emissive.setHex(0xff8a3d); coilM.emissiveIntensity = 0.7 * (0.5 - 0.5 * s); plM.emissive.setHex(0x7fd8ff); plM.emissiveIntensity = 0.7 * (0.5 + 0.5 * s);
    orb.scale.setScalar(1 + 0.3 * Math.abs(s));
  };
  r.glowMats.push(orbM);
};

const stackup: Builder = (r) => {
  r.dist = 7.6; r.lookY = 0.4;
  const gM = M(COL.copper, { metalness: 0.7, roughness: 0.35 }); const g1 = box(gM), g2 = box(gM);
  const die = box(M(COL.mask, { transparent: true, opacity: 0.75 })); const trM = M(COL.gold, { metalness: 0.6, roughness: 0.25 }); const a = box(trM), b = box(trM); r.root.add(g1, g2, die, a, b);
  const L = 3.8; const pa = ball(M(0xffffff, { emissive: 0x7fd8ff, emissiveIntensity: 1.6, clearcoat: 0 }), 0.1), pb = ball(M(0xffffff, { emissive: 0xffa0c0, emissiveIntensity: 1.6, clearcoat: 0 }), 0.1); r.root.add(pa, pb);
  r.onSet = () => { r.goal("w", 0.25 + 0.7 * nrm(num(r.v, "w", 0.15), 0.05, 0.5)); r.goal("h", 0.3 + 0.7 * nrm(num(r.v, "h", 0.1), 0.05, 0.5)); r.goal("s", 0.2 + 0.9 * nrm(num(r.v, "s", 0.15), 0.05, 0.6)); r.goal("oz", 0.04 + 0.1 * nrm(Number(str(r.v, "oz", "1")), 0.5, 2)); r.goal("strip", str(r.v, "kind", "microstrip") === "stripline" ? 1 : 0); };
  r.onSet(r);
  r.onTick = (rr) => {
    const w = rr.g("w"), h = rr.g("h"), s = rr.g("s"), t = rr.g("oz"), st = rr.g("strip"); const gap = h * (1 + st);
    g1.scale.set(3.6, 0.1, L); g1.position.y = 0.05; die.scale.set(3.6, gap, L); die.position.y = 0.1 + gap / 2;
    g2.scale.set(3.6, 0.1 * st + 0.0001, L); g2.position.y = 0.1 + gap + 0.05 * st; g2.visible = st > 0.5;
    const ty = 0.1 + h + (st > 0.5 ? 0 : t / 2) + (st > 0.5 ? 0 : h * 0) ; const yy = st > 0.5 ? 0.1 + h : 0.1 + gap + t / 2;
    const off = s / 2 + w / 2; a.scale.set(w, t, L); b.scale.set(w, t, L); a.position.set(-off, yy, 0); b.position.set(off, yy, 0); void ty;
    const sp = 1.4; pa.position.set(-off, yy + 0.1, ((rr.t * sp) % L) - L / 2); pb.position.set(off, yy + 0.1, ((rr.t * sp + L / 2) % L) - L / 2);
  };
  r.glowMats.push(trM);
};

const divider: Builder = (r) => {
  r.dist = 9; r.lookY = 1.4;
  const H = 2.8; const bM = M(0xe9d7a8); const r1 = cyl(bM, 32), r2 = cyl(bM, 32); const capM = M(COL.dark); const bandM = M(0xc0392b);
  const b1 = cyl(bandM, 32), b2 = cyl(bandM, 32); r.root.add(r1, r2, b1, b2); r.root.position.y = 0;
  const rail = box(M(0xc7ccd6, { metalness: 0.8 })); rail.scale.set(0.05, H + 0.4, 0.05); rail.position.set(0, H / 2 + 0.2, 0); r.root.add(rail); void capM;
  const barM = M(0x7fd8ff, { transparent: true, opacity: 0.5, emissive: 0x2a8ac0, emissiveIntensity: 0.4 }); const bar = box(barM); r.root.add(bar);
  const nodeM = M(COL.gold, { emissive: COL.gold, emissiveIntensity: 0.5 }); const node = ball(nodeM, 0.2); r.root.add(node);
  const cur = dots(r, 12, 0xfff1b0, 0.045);
  r.onSet = () => { const a = num(r.v, "r1", 10), b = num(r.v, "r2", 10); r.goal("rat", b / Math.max(a + b, 1e-9)); r.goal("cur", 0.3 + 1.6 * nrm(lg(num(r.v, "vin", 5) / Math.max(a + b, 1e-3)), -3, 1)); };
  r.onSet(r);
  r.onTick = (rr) => {
    const rat = rr.g("rat"); const h2 = Math.max(H * rat, 0.25), h1 = Math.max(H - h2, 0.25);
    r2.scale.set(0.38, h2 - 0.1, 0.38); r2.position.set(0, h2 / 2 + 0.05, 0); r1.scale.set(0.38, h1 - 0.1, 0.38); r1.position.set(0, h2 + h1 / 2 - 0.05, 0);
    b1.scale.set(0.4, 0.12, 0.4); b1.position.set(0, h2 + h1 / 2, 0); b2.scale.set(0.4, 0.12, 0.4); b2.position.set(0, h2 / 2 + 0.05, 0);
    node.position.set(0.55, h2 + Math.sin(rr.t * 3) * 0.03, 0); node.scale.setScalar(1 + 0.15 * Math.sin(rr.t * 4));
    bar.scale.set(0.35, Math.max(h2, 0.02), 0.35); bar.position.set(1.0, h2 / 2, 0);
    cur.forEach((d, i) => { const s = (rr.t * rr.g("cur") * 0.4 + i / cur.length) % 1; d.position.set(-0.55, (1 - s) * H, 0); });
  };
  r.glowMats.push(nodeM);
};

const rcm: Builder = (r) => {
  r.dist = 8.6; r.lookY = 0.9;
  const resM = M(0xe9d7a8); const res = cyl(resM, 32); res.rotation.z = Math.PI / 2; res.scale.set(0.32, 1.5, 0.32); res.position.set(-1.7, 1.5, 0);
  const band = M(0xc0392b); [-0.3, 0, 0.3].forEach((x) => { const b = cyl(band, 32); b.rotation.z = Math.PI / 2; b.scale.set(0.34, 0.1, 0.34); b.position.set(-1.7 + x * 1.0, 1.5, 0); r.root.add(b); });
  const capM = M(0xcfe3ff, { transparent: true, opacity: 0.35 }); const cap = cyl(capM, 40); cap.scale.set(0.7, 1.5, 0.7); cap.position.set(1.0, 0.8, 0);
  const fillM = M(0x14c8a8, { emissive: 0x14c8a8, emissiveIntensity: 0.4 }); const fill = cyl(fillM, 40);
  const wm = M(0xc7ccd6, { metalness: 0.8 }); const w1 = box(wm), w2 = box(wm), w3 = box(wm); w1.scale.set(1.9, 0.04, 0.04); w1.position.set(-0.4, 1.5, 0); w2.scale.set(0.04, 0.8, 0.04); w2.position.set(1.0, 1.9, 0); w3.scale.set(0.04, 0.04, 0.04);
  r.root.add(res, cap, fill, w1, w2);
  const N = 60; const geo = new THREE.BufferGeometry(); geo.setAttribute("position", new THREE.BufferAttribute(new Float32Array(N * 3), 3)); const curve = new THREE.Line(geo, new THREE.LineBasicMaterial({ color: 0xffd36a })); r.root.add(curve);
  const dot = ball(M(0xffffff, { emissive: 0xffd36a, emissiveIntensity: 1.4, clearcoat: 0 }), 0.09); r.root.add(dot);
  r.onSet = () => { const tau = num(r.v, "r", 1) * num(r.v, "c", 1000) * 1e-3; r.goal("k", 1.5 + 7 * (1 - nrm(lg(tau), -3, 3))); };
  r.onSet(r);
  r.onTick = (rr) => {
    const k = rr.g("k"); const p = (rr.t % 4) / 3; const q = Math.min(p, 1); const v = 1 - Math.exp(-q * k) * 1; const vv = p > 1 ? Math.max(0, 1 - (p - 1) * 3) * (1 - Math.exp(-k)) : v;
    const h = Math.max(vv * 1.45, 0.01); fill.scale.set(0.62, h, 0.62); fill.position.set(1.0, 0.8 - 0.75 + h / 2, 0);
    const arr = geo.attributes.position as THREE.BufferAttribute; for (let i = 0; i < N; i++) { const x = i / (N - 1); arr.setXYZ(i, -2 + x * 2.2, -0.5 + (1 - Math.exp(-x * k)) * 1.2 + 0.0, 1.2); } arr.needsUpdate = true;
    const xx = Math.min(p, 1); dot.position.set(-2 + xx * 2.2, -0.5 + (1 - Math.exp(-xx * k)) * 1.2, 1.2);
  };
  r.glowMats.push(fillM);
};

function uartErr(v: Vals): number { const clk = num(v, "clk", 16) * 1e6, N = Number(str(v, "oversampling", "16")), baud = Math.max(num(v, "baud", 115200), 1); const div = Math.max(1, Math.round(clk / (N * baud))); return (clk / (N * div) / baud - 1) * 100; }
const uart: Builder = (r) => {
  r.dist = 7.2; r.lookY = 0.7;
  const bits = [0, 1, 0, 1, 0, 1, 0, 1, 0, 1]; const P = 0.36;
  const cells = bits.map((b) => { const m = box(M(b ? 0x14c8a8 : 0x3a4a6a)); r.root.add(m); return m; });
  const tickM = M(0xffd36a, { emissive: 0xffd36a, emissiveIntensity: 1, clearcoat: 0 }); const ticks = bits.map(() => { const m = ball(tickM, 0.07); r.root.add(m); return m; });
  const beam = box(M(0xffffff, { transparent: true, opacity: 0.25, clearcoat: 0 })); r.root.add(beam);
  r.onSet = () => { r.goal("err", r.o ? outN(r.o, 2, uartErr(r.v)) : uartErr(r.v)); };
  r.onSet(r);
  r.onTick = (rr) => {
    const err = rr.g("err") / 100; const x0 = -(bits.length * P) / 2;
    cells.forEach((c, i) => { const hgt = bits[i] ? 0.8 : 0.2; c.scale.set(P * 0.9, hgt, 0.5); c.position.set(x0 + i * P + P / 2, hgt / 2 + 0.05, 0); });
    const scan = Math.floor((rr.t * 3) % (bits.length + 3));
    ticks.forEach((tk, i) => { const x = x0 + (i * P + P / 2) * (1 + err); const off = Math.abs(x - (x0 + i * P + P / 2)) / P; tk.position.set(x, 1.25, 0); tk.scale.setScalar(i === scan ? 1.8 : 1); (tk.material as THREE.MeshPhysicalMaterial).color.setHex(off > 0.5 ? COL.fail : 0xffd36a); });
    const bx = x0 + (Math.min(scan, bits.length - 1) * P + P / 2) * (1 + err); beam.scale.set(0.05, 1.3, 0.7); beam.position.set(bx, 0.7, 0);
  };
};

const decoupling: Builder = (r) => {
  r.dist = 8; r.lookY = 0.7;
  const chip = box(M(0x232a3a)); chip.scale.set(1.3, 0.28, 1.3); chip.position.set(-0.8, 0.28, 0); r.root.add(chip);
  const pinM = M(0xc7ccd6, { metalness: 0.8 }); for (let i = 0; i < 5; i++) for (const s of [-1, 1]) { const p = box(pinM); p.scale.set(0.12, 0.06, 0.18); p.position.set(-0.8 + (i - 2) * 0.25, 0.14, s * 0.72); r.root.add(p); }
  const capM = M(0x2a7bd6, { emissive: 0x2a7bd6, emissiveIntensity: 0.3 }); const cap = cyl(capM, 36); r.root.add(cap);
  const rail = box(M(COL.gold, { metalness: 0.6 })); rail.scale.set(0.05, 0.05, 0.05); void rail;
  const N = 90; const geo = new THREE.BufferGeometry(); geo.setAttribute("position", new THREE.BufferAttribute(new Float32Array(N * 3), 3)); const line = new THREE.Line(geo, new THREE.LineBasicMaterial({ color: 0xffd36a })); r.root.add(line);
  const sparkM = M(0xffffff, { emissive: 0xff8a3d, emissiveIntensity: 2, clearcoat: 0 }); const spark = ball(sparkM, 0.18); r.root.add(spark);
  const cuM = box(M(COL.copper, { metalness: 0.7 })); cuM.scale.set(4, 0.04, 0.4); cuM.position.set(0, 0.02, 0); r.root.add(cuM);
  r.onSet = () => { const vcc = num(r.v, "vcc", 3.3), di = num(r.v, "di", 100), dp = num(r.v, "drop", 5), f = num(r.v, "f", 10); const C = r.o ? outN(r.o, 0, 0.03) : ((di * 1e-3) * (1 / (2 * f * 1e6)) / Math.max(vcc * dp / 100, 1e-6)) * 1e6; r.goal("cap", 0.22 + 0.5 * nrm(lg(C), -3, 1)); r.goal("dip", 0.1 + 0.55 * nrm(dp, 1, 20) * 1.0); r.goal("rate", 0.6 + 1.6 * nrm(lg(f), -1, 2.5)); };
  r.onSet(r);
  r.onTick = (rr) => {
    const c = rr.g("cap"); cap.scale.set(c, c * 1.6, c); cap.position.set(1.25, c * 0.8, 0);
    const ph = (rr.t * rr.g("rate") * 0.5) % 1; const px = mix(-2, 2, ph); spark.position.set(-0.8, 0.5, 0); spark.scale.setScalar(0.6 + 0.9 * Math.max(0, Math.sin(ph * Math.PI * 2)));
    const arr = geo.attributes.position as THREE.BufferAttribute;
    for (let i = 0; i < N; i++) { const x = (i / (N - 1)) * 4 - 2; const d = x - px; const dip = rr.g("dip") * Math.exp(-(d * d) / 0.18) * (1 - (rr.status === "pass" ? 0.0 : 0)); arr.setXYZ(i, x, 1.45 - dip, -1.2); } arr.needsUpdate = true;
    capM.emissiveIntensity = 0.2 + 0.8 * Math.abs(Math.sin(ph * Math.PI * 2));
  };
  r.glowMats.push(sparkM);
};

const annular: Builder = (r) => {
  const slab = box(M(COL.board)); slab.scale.set(3.4, 0.18, 3.4); slab.position.y = 0.09; r.root.add(slab);
  const padM = M(COL.gold, { metalness: 0.6, roughness: 0.25 }); const pad = cyl(padM, 56); r.root.add(pad);
  const hole = cyl(M(0x0a0c12, { clearcoat: 0 }), 56); r.root.add(hole);
  const ringM = M(0xffffff, { transparent: true, opacity: 0.0 }); void ringM;
  r.onSet = () => { const p = num(r.v, "pad", 0.6), h = num(r.v, "hole", 0.3); const rp = 0.55 + 1.0 * nrm(p, 0.3, 2); r.goal("rp", rp); r.goal("rh", Math.min(rp * (h / Math.max(p, 1e-6)), rp * 0.92)); r.goal("off", rp * ((num(r.v, "hole_tol", 0.05) + num(r.v, "registration", 0.05)) / Math.max(p / 2, 1e-6))); };
  r.onSet(r);
  r.onTick = (rr) => {
    const rp = rr.g("rp"), rh = rr.g("rh"); pad.scale.set(rp, 0.06, rp); pad.position.set(0, 0.21, 0);
    const wob = Math.sin(rr.t * 1.6) * Math.min(rr.g("off"), rp - rh); hole.scale.set(rh, 0.08, rh); hole.position.set(wob, 0.22, 0);
    const worst = rp - rh - Math.abs(wob) < Math.max(0.02, 0.18 * rp); padM.emissive.setHex(worst ? COL.fail : 0x000000); padM.emissiveIntensity = worst ? 0.35 : 0;
  };
  r.glowMats.length = 0;
};

const maskm: Builder = (r) => {
  const slab = box(M(0x6a5a3a)); slab.scale.set(4.2, 0.14, 2.2); slab.position.y = 0.07; r.root.add(slab);
  const padM = M(COL.gold, { metalness: 0.6, roughness: 0.25 }); const pa = box(padM), pb = box(padM); r.root.add(pa, pb);
  const mm = M(COL.mask, { transparent: true, opacity: 0.85 }); const left = box(mm), dam = box(M(COL.pass, { emissive: COL.pass, emissiveIntensity: 0.5 })), right = box(mm); r.root.add(left, dam, right);
  r.glowMats.push(dam.material as THREE.MeshPhysicalMaterial);
  r.onSet = () => { r.goal("pad", num(r.v, "pad", 0.3)); r.goal("pitch", num(r.v, "pitch", 0.5)); r.goal("exp", num(r.v, "expansion", 0.05)); r.goal("smd", str(r.v, "style", "nsmd") === "smd" ? 1 : 0); };
  r.onSet(r);
  r.onTick = (rr) => {
    const pad = rr.g("pad"), pitch = rr.g("pitch"), ex = rr.g("exp"), smd = rr.g("smd"); const S = 2.4 / Math.max(pitch + pad, 0.2);
    const ow = (pad + 2 * ex * (1 - 2 * smd)) * S; const pw = pad * S; const cx = (pitch * S) / 2; const X = 2.1;
    pa.scale.set(pw, 0.05, 1.6); pa.position.set(-cx, 0.165, 0); pb.scale.set(pw, 0.05, 1.6); pb.position.set(cx, 0.165, 0);
    const lEnd = -cx - ow / 2, rStart = cx + ow / 2; const lw = Math.max(X + lEnd, 0.001); left.scale.set(lw, 0.07, 2.2); left.position.set(-X + lw / 2, 0.215, 0); right.scale.set(Math.max(X - rStart, 0.001), 0.07, 2.2); right.position.set((X + rStart) / 2, 0.215, 0);
    const dw = Math.max(rStart - cx * 2 + ow / 2 * 0 - 0, 0); void dw; const dl = -cx + ow / 2, dr = cx - ow / 2; const dwid = Math.max(dr - dl, 0.001); dam.scale.set(dwid, 0.1 + 0.05 * Math.sin(rr.t * 4), 2.2); (dam.material as THREE.MeshPhysicalMaterial).color.setHex(rr.status === "fail" ? COL.fail : rr.status === "warn" ? COL.warn : COL.pass); dam.position.set((dl + dr) / 2, 0.235, 0); dam.visible = dr > dl;
  };
};

const paste: Builder = (r) => {
  const slab = box(M(COL.board)); slab.scale.set(3.4, 0.14, 3.4); slab.position.y = 0.07; r.root.add(slab);
  const pad = box(M(0xb8bfc9, { metalness: 0.8, roughness: 0.3 })); pad.scale.set(2.6, 0.05, 2.6); pad.position.y = 0.165; r.root.add(pad);
  const cm = M(0xcfd6e2, { metalness: 0.5, roughness: 0.2 }); const cells: THREE.Mesh[] = []; for (let i = 0; i < 16; i++) { const c = box(cm); r.root.add(c); cells.push(c); }
  r.onSet = () => { const L = num(r.v, "length", 3.2), W = num(r.v, "width", 3.2), cov = num(r.v, "coverage", 65), n = Number(str(r.v, "grid", "3")); const a = Math.sqrt((cov / 100) * L * W) / n; r.goal("n", n); r.goal("a", (a / L) * 2.6); r.goal("thk", 0.08 + 0.5 * nrm(num(r.v, "stencil", 0.125), 0.05, 0.3)); };
  r.onSet(r);
  r.onTick = (rr) => {
    const n = Math.round(rr.g("n")), a = rr.g("a"), p = 2.6 / n;
    cells.forEach((c, i) => { const ix = i % 4, iy = Math.floor(i / 4); const on = ix < n && iy < n; c.visible = on; if (!on) return; const wave = 0.5 + 0.5 * Math.sin(rr.t * 2.2 + (ix + iy) * 0.8); const hh = rr.g("thk") * (0.8 + 0.4 * wave); c.scale.set(a, hh, a); c.position.set(-1.3 + p / 2 + ix * p, 0.19 + hh / 2, -1.3 + p / 2 + iy * p); });
  };
};

const copperm: Builder = (r) => {
  r.dist = 10; r.lookY = 1.5;
  const grp = new THREE.Group(); r.root.add(grp); const slabs: THREE.Mesh[] = []; const cus: THREE.Mesh[] = [];
  const dm = M(0x2a8f62); const cuM = M(COL.gold, { metalness: 0.6, roughness: 0.25 });
  for (let i = 0; i < 6; i++) { const d = box(dm); d.scale.set(3.2, 0.2, 2.2); grp.add(d); slabs.push(d); const c = box(cuM); grp.add(c); cus.push(c); }
  r.onSet = () => { for (let i = 1; i <= 6; i++) r.goal(`l${i}`, num(r.v, `l${i}`, 50) / 100); const top = r.g("l1") + 0; void top; };
  r.onSet(r); let ang = 0, vel = 0;
  r.onTick = (rr, dt) => {
    for (let i = 0; i < 6; i++) { const y = 2.2 - i * 0.42; slabs[i].position.y = y; const d = clamp(rr.g(`l${i + 1}`), 0, 1); cus[i].scale.set(3.2, 0.03 + 0.2 * d, 2.2); cus[i].position.y = y + 0.1 + (0.03 + 0.2 * d) / 2; }
    const imb = (rr.g("l1") + rr.g("l2") + rr.g("l3")) - (rr.g("l4") + rr.g("l5") + rr.g("l6")); const target = clamp(imb / 1.5, -1, 1) * 0.32;
    vel += (target - ang) * 30 * dt; vel *= Math.exp(-dt * 4); ang += vel * dt; grp.rotation.z = ang; grp.position.y = 0.2;
  };
};

const aspect: Builder = (r) => {
  r.dist = 8.6; r.lookY = 1.0;
  const slabM = M(COL.board); const slab = box(slabM); r.root.add(slab);
  const holeM = M(0x07080c, { clearcoat: 0 }); const hole = cyl(holeM, 40); r.root.add(hole);
  const bitM = M(0xd7dde8, { metalness: 0.85, roughness: 0.2 }); const bit = cyl(bitM, 24); r.root.add(bit); const tip = new THREE.Mesh(new THREE.ConeGeometry(1, 1, 24), bitM); r.root.add(tip);
  r.onSet = () => { r.goal("th", 0.35 + 1.6 * nrm(num(r.v, "thickness", 1.6), 0.2, 3.2)); r.goal("d", 0.07 + 0.35 * nrm(num(r.v, "drill", 0.2), 0.05, 0.8)); };
  r.onSet(r);
  r.onTick = (rr) => {
    const th = rr.g("th"), d = rr.g("d"); slab.scale.set(3.2, th, 3.2); slab.position.y = th / 2;
    hole.scale.set(d * 1.02, th + 0.02, d * 1.02); hole.position.y = th / 2;
    const dep = 0.5 + 0.5 * Math.sin(rr.t * 1.8); const tipY = th + 0.9 - dep * (th + 1.0); const len = 2.2;
    bit.scale.set(d * 0.9, len, d * 0.9); bit.position.set(0, tipY + 0.25 + len / 2, 0); bit.rotation.y = rr.t * 12; tip.scale.set(d * 0.9, 0.5, d * 0.9); tip.rotation.x = Math.PI; tip.position.set(0, tipY + 0.25, 0);
    const bad = rr.status === "fail" ? COL.fail : rr.status === "warn" ? COL.warn : 0x000000; bitM.emissive.setHex(bad); bitM.emissiveIntensity = bad ? 0.5 : 0;
  };
};

function traceWidthMm(v: Vals): number { const I = num(v, "i", 1), dT = Math.max(num(v, "dt", 10), 0.1), k = str(v, "layer", "external") === "internal" ? 0.024 : 0.048; const oz = Number(str(v, "oz", "1")); const area = Math.pow(I / (k * Math.pow(dT, 0.44)), 1 / 0.725); return (area / (1.378 * oz)) * 0.0254; }
const trace: Builder = (r) => {
  const slab = box(M(COL.board)); slab.scale.set(4, 0.14, 2.4); slab.position.y = 0.07; r.root.add(slab);
  const trM = M(COL.copper, { metalness: 0.7, roughness: 0.3 }); const tr = box(trM); r.root.add(tr);
  const cur = dots(r, 16, 0xfff1b0, 0.05); const heat = dots(r, 10, 0xff6a3d, 0.1); heat.forEach((h) => { (h.material as THREE.MeshPhysicalMaterial).transparent = true; });
  r.onSet = () => { const w = r.o ? outN(r.o, 0, traceWidthMm(r.v)) : traceWidthMm(r.v); r.goal("w", 0.07 + 0.8 * nrm(w, 0.05, 2.5)); r.goal("dt", nrm(num(r.v, "dt", 10), 0, 60)); r.goal("i", 0.4 + 1.6 * nrm(lg(num(r.v, "i", 1)), -1, 1.3)); };
  r.onSet(r);
  r.onTick = (rr) => {
    const w = rr.g("w"), h = rr.g("dt"); tr.scale.set(3.8, 0.07, w); tr.position.set(0, 0.175, 0);
    trM.emissive.setHex(0xff3d1a); trM.emissiveIntensity = 1.4 * h; trM.color.setHex(COL.copper).lerp(new THREE.Color(0xff7a3d), h);
    cur.forEach((d, i) => { d.position.set(((rr.t * rr.g("i") * 0.7 + i / cur.length) % 1) * 3.6 - 1.8, 0.27, 0); });
    heat.forEach((d, i) => { const s = (rr.t * 0.4 + i / heat.length) % 1; d.position.set(((i * 0.77) % 1) * 3 - 1.5, 0.3 + s * 1.4, (i % 3 - 1) * 0.15); d.scale.setScalar(0.5 + s); (d.material as THREE.MeshPhysicalMaterial).opacity = (1 - s) * 0.5 * h; d.visible = h > 0.04; });
  };
  r.glowMats.length = 0;
};

const viam: Builder = (r) => {
  r.dist = 8; r.lookY = 0.8;
  const slab = box(M(COL.board, { transparent: true, opacity: 0.55 })); r.root.add(slab);
  const platM = M(COL.gold, { metalness: 0.6, roughness: 0.25, side: THREE.DoubleSide }); const barrel = cyl(platM, 48, true); r.root.add(barrel);
  const inner = cyl(M(0x2a1f10, { side: THREE.BackSide, clearcoat: 0 }), 48, true); r.root.add(inner);
  const topP = new THREE.Mesh(new THREE.RingGeometry(0.5, 1, 48), platM), botP = new THREE.Mesh(new THREE.RingGeometry(0.5, 1, 48), platM); topP.rotation.x = -Math.PI / 2; botP.rotation.x = Math.PI / 2; r.root.add(topP, botP);
  const cur = dots(r, 14, 0xfff1b0, 0.05);
  r.onSet = () => { r.goal("len", 0.8 + 1.8 * nrm(num(r.v, "length", 1.6), 0.2, 3.2)); r.goal("ro", 0.3 + 0.55 * nrm(num(r.v, "drill", 0.3), 0.1, 0.8)); r.goal("wall", 0.04 + 0.2 * nrm(num(r.v, "plating", 0.025), 0.005, 0.07)); const A = Math.PI * (num(r.v, "plating", 0.025) / 0.0254) * ((num(r.v, "drill", 0.3) + num(r.v, "plating", 0.025)) / 0.0254); const I = r.o ? outN(r.o, 0, 0) : 0.024 * Math.pow(Math.max(num(r.v, "dt", 10), 0.1), 0.44) * Math.pow(A, 0.725); r.goal("I", 0.3 + 1.6 * nrm(lg(I), -1, 1.2)); r.goal("heat", nrm(num(r.v, "dt", 10), 0, 60)); };
  r.onSet(r);
  r.onTick = (rr) => {
    const len = rr.g("len"), ro = rr.g("ro"), wall = rr.g("wall"); slab.scale.set(3.2, len, 3.2); slab.position.y = len / 2;
    barrel.scale.set(ro, len + 0.04, ro); barrel.position.y = len / 2; inner.scale.set(Math.max(ro - wall, 0.05), len + 0.04, Math.max(ro - wall, 0.05)); inner.position.y = len / 2;
    topP.scale.set(ro + 0.35, ro + 0.35, 1); topP.position.y = len + 0.025; botP.scale.set(ro + 0.35, ro + 0.35, 1); botP.position.y = -0.025;
    (topP.geometry as THREE.RingGeometry); platM.emissive.setHex(0xff5a1f); platM.emissiveIntensity = 0.8 * rr.g("heat");
    cur.forEach((d, i) => { const s = (rr.t * rr.g("I") * 0.5 + i / cur.length) % 1; const a = i * 2.4; const rad = ro - wall / 2; d.position.set(Math.cos(a) * rad, len + 0.2 - s * (len + 0.4), Math.sin(a) * rad); });
  };
};

const MODELS: Record<string, Builder> = { microstrip, power, skin, lc: lcm, stackup, divider, rc: rcm, uart, decoupling, annular, mask: maskm, paste, copper: copperm, aspect, trace, via: viam };

export function makeRig(id: string, hue: number): Rig | null {
  const b = MODELS[id]; if (!b) return null;
  const r = new Rig(hue); b(r); return r;
}

/* ------------------------------------------------------------------ hub: one renderer for every card */

interface View { rig: Rig; ctx: CanvasRenderingContext2D; visible: boolean; dirty: boolean }
let renderer: THREE.WebGLRenderer | null = null;
let failed = false;
const views = new Set<View>();
let raf = 0, last = 0;
const reduced = () => typeof window !== "undefined" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

function ensureRenderer(): boolean {
  if (renderer) return true;
  if (failed) return false;
  try {
    const c = document.createElement("canvas");
    renderer = new THREE.WebGLRenderer({ canvas: c, antialias: true, alpha: true, powerPreference: "low-power" });
    renderer.setPixelRatio(1); renderer.setSize(VIEW_W, VIEW_H, false); renderer.setClearColor(0x000000, 0);
    return true;
  } catch { failed = true; return false; }
}

function loop(ts: number) {
  const dt = last ? Math.min(0.05, (ts - last) / 1000) : 0.016; last = ts;
  const still = reduced();
  for (const v of views) {
    if (!v.visible || !renderer) continue;
    if (still && !v.dirty) continue;
    v.rig.tick(still ? 1 : dt); v.dirty = false;
    renderer.render(v.rig.scene, v.rig.camera);
    v.ctx.clearRect(0, 0, VIEW_W, VIEW_H); v.ctx.drawImage(renderer.domElement, 0, 0);
  }
  raf = views.size ? requestAnimationFrame(loop) : 0; if (!raf) last = 0;
}

export function attachView(canvas: HTMLCanvasElement, rig: Rig): { setVisible(v: boolean): void; dirty(): void; detach(): void } | null {
  if (!ensureRenderer()) return null;
  const ctx = canvas.getContext("2d"); if (!ctx) return null;
  const view: View = { rig, ctx, visible: false, dirty: true };
  views.add(view); if (!raf) raf = requestAnimationFrame(loop);
  return { setVisible: (v) => { view.visible = v; view.dirty = true; }, dirty: () => { view.dirty = true; }, detach: () => { views.delete(view); rig.dispose(); } };
}
