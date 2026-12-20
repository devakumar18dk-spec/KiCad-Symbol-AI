import type { FootprintPad } from "@/lib/footprintApi";

export function padsToCsv(pads: FootprintPad[]): string {
  const head = "pad,type,shape,x_mm,y_mm,width_mm,height_mm,drill_mm,layers";
  const rows = pads.map((p) =>
    [p.number, p.kind, p.shape, p.x, p.y, p.width, p.height, p.drill ?? "", (p.layers ?? ["F.Cu", "F.Mask"]).join(" ")]
      .map((v) => (typeof v === "number" ? String(Math.round(v * 1e4) / 1e4) : v))
      .join(",")
  );
  return [head, ...rows].join("\n") + "\n";
}
