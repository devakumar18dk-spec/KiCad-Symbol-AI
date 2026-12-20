"use client";

import { useEffect, useRef } from "react";
import * as THREE from "three";
import type { ModelPreview } from "@/lib/packageApi";

/**
 * Interactive 3D view of a generated package: drag to orbit, scroll to zoom, double-click to reset.
 * The model arrives in KiCad space (z up, board top at z = 0) and sits on a 1.6 mm board slab.
 */
export function Model3DView({ preview, className = "" }: { preview: ModelPreview; className?: string }) {
  const host = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const el = host.current;
    if (!el) return;
    let renderer: THREE.WebGLRenderer;
    try {
      renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
    } catch {
      el.dataset.webgl = "unavailable";
      return;
    }
    el.dataset.webgl = "ok";
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.setClearColor(0x000000, 0);
    renderer.domElement.style.cssText = "display:block;width:100%;height:100%;touch-action:none;cursor:grab";
    renderer.domElement.setAttribute("data-testid", "model3d-canvas");
    el.appendChild(renderer.domElement);

    const scene = new THREE.Scene();
    scene.add(new THREE.HemisphereLight(0xffffff, 0x8890a8, 1.1));
    const sun = new THREE.DirectionalLight(0xffffff, 2.4); sun.position.set(6, 10, 7); scene.add(sun);
    const fill = new THREE.DirectionalLight(0xbfd4ff, 0.9); fill.position.set(-8, 4, -6); scene.add(fill);

    const [x0, y0, z0, x1, y1, z1] = preview.bbox;
    const cx = (x0 + x1) / 2, cy = (y0 + y1) / 2;
    const size = Math.max(x1 - x0, y1 - y0, z1 - z0, 1);
    const root = new THREE.Group();
    root.rotation.x = -Math.PI / 2; // KiCad (x, y, z up)  ->  three (x, z, -y)
    scene.add(root);

    const toDispose: { dispose(): void }[] = [];
    const lineMat = new THREE.LineBasicMaterial({ color: 0x000000, transparent: true, opacity: 0.28 });
    toDispose.push(lineMat);
    for (const s of preview.solids) {
      const geo = new THREE.BufferGeometry();
      geo.setAttribute("position", new THREE.Float32BufferAttribute(s.positions, 3));
      geo.computeVertexNormals();
      const c = new THREE.Color().setRGB(s.color[0], s.color[1], s.color[2], THREE.SRGBColorSpace);
      const metal = Math.max(...s.color) > 0.6;
      const mat = new THREE.MeshPhysicalMaterial({ color: c, metalness: metal ? 0.85 : 0.05, roughness: metal ? 0.28 : 0.42, clearcoat: metal ? 0 : 0.5, clearcoatRoughness: 0.25 });
      const mesh = new THREE.Mesh(geo, mat);
      root.add(mesh);
      const edges = new THREE.EdgesGeometry(geo, 25);
      root.add(new THREE.LineSegments(edges, lineMat));
      toDispose.push(geo, mat, edges);
    }
    // the board
    const margin = Math.max(1, size * 0.5);
    const bw = (x1 - x0) + margin * 2, bh = (y1 - y0) + margin * 2;
    const boardGeo = new THREE.BoxGeometry(bw, bh, 1.6);
    const boardMat = new THREE.MeshPhysicalMaterial({ color: 0x1f8a5b, roughness: 0.5, clearcoat: 0.6, transparent: true, opacity: 0.92 });
    const board = new THREE.Mesh(boardGeo, boardMat);
    board.position.set(cx, cy, -0.8 - 0.01);
    root.add(board);
    toDispose.push(boardGeo, boardMat);

    const camera = new THREE.PerspectiveCamera(32, 1, 0.1, 500);
    const target = new THREE.Vector3(cx, (z0 + z1) / 2 * 0.6, -cy);
    const home = { theta: 0.7, phi: 1.0, r: size * 3.0 + 2.5 };
    const view = { ...home };
    const place = () => {
      camera.position.set(
        target.x + view.r * Math.sin(view.phi) * Math.sin(view.theta),
        target.y + view.r * Math.cos(view.phi),
        target.z + view.r * Math.sin(view.phi) * Math.cos(view.theta),
      );
      camera.lookAt(target);
    };

    const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    let dragging = false, lastX = 0, lastY = 0, idle = 0, alive = true, visible = true;
    const draw = () => { place(); renderer.render(scene, camera); };
    const resize = () => {
      const w = Math.max(el.clientWidth, 10), h = Math.max(el.clientHeight, 10);
      renderer.setSize(w, h, false);
      camera.aspect = w / h; camera.updateProjectionMatrix(); draw();
    };
    const ro = new ResizeObserver(resize); ro.observe(el);
    const io = new IntersectionObserver(([e]) => { visible = e.isIntersecting; }); io.observe(el);

    const cvs = renderer.domElement;
    const down = (e: PointerEvent) => { dragging = true; lastX = e.clientX; lastY = e.clientY; idle = 0; cvs.setPointerCapture(e.pointerId); cvs.style.cursor = "grabbing"; };
    const move = (e: PointerEvent) => {
      if (!dragging) return;
      view.theta -= (e.clientX - lastX) * 0.012;
      view.phi = Math.min(1.5, Math.max(0.15, view.phi - (e.clientY - lastY) * 0.01));
      lastX = e.clientX; lastY = e.clientY; if (reduce) draw();
    };
    const up = () => { dragging = false; cvs.style.cursor = "grab"; };
    const wheel = (e: WheelEvent) => { e.preventDefault(); view.r = Math.min(size * 8 + 8, Math.max(size * 1.2, view.r * (1 + Math.sign(e.deltaY) * 0.08))); idle = 0; if (reduce) draw(); };
    const reset = () => { Object.assign(view, home); if (reduce) draw(); };
    cvs.addEventListener("pointerdown", down); cvs.addEventListener("pointermove", move); cvs.addEventListener("pointerup", up);
    cvs.addEventListener("pointercancel", up); cvs.addEventListener("wheel", wheel, { passive: false }); cvs.addEventListener("dblclick", reset);

    let raf = 0, last = performance.now();
    const loop = (t: number) => {
      if (!alive) return;
      const dt = Math.min(0.05, (t - last) / 1000); last = t;
      if (visible) {
        idle += dt;
        if (!dragging && idle > 1.5 && !reduce) view.theta += dt * 0.35;
        draw();
      }
      raf = requestAnimationFrame(loop);
    };
    if (!reduce) raf = requestAnimationFrame(loop);

    return () => {
      alive = false; cancelAnimationFrame(raf); ro.disconnect(); io.disconnect();
      cvs.removeEventListener("pointerdown", down); cvs.removeEventListener("pointermove", move); cvs.removeEventListener("pointerup", up);
      cvs.removeEventListener("pointercancel", up); cvs.removeEventListener("wheel", wheel); cvs.removeEventListener("dblclick", reset);
      toDispose.forEach((d) => d.dispose());
      renderer.dispose(); cvs.remove();
    };
  }, [preview]);

  return (
    <div
      ref={host} data-testid="model3d" data-solids={preview.solid_count}
      role="img" aria-label={`3D model of ${preview.name}. Drag to rotate, scroll to zoom, double-click to reset.`}
      className={`relative overflow-hidden rounded-xl border border-ink-700 ${className}`}
      style={{ background: "radial-gradient(120% 90% at 50% 15%, rgb(var(--ink-800)), rgb(var(--ink-950)))" }}
    />
  );
}
