/** One datasheet becomes a symbol and a footprint, then three EDA formats. Traces draw in once on load (the page's single motion). */
export function PipelineArt() {
  const gold = "rgb(var(--gold-400))";
  const trace = (d: string, delay: number) => (
    <path d={d} pathLength={600} className="animate-trace" style={{ animationDelay: `${delay}s` }} stroke={gold} strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" fill="none" />
  );
  const box = { fill: "rgb(var(--ink-800))", stroke: "rgb(var(--ink-600))", strokeWidth: 1.2 } as const;
  const label = { fill: "rgb(var(--n-200))", fontFamily: "var(--font-plex-mono), monospace", fontSize: 12 } as const;
  const faint = { fill: "rgb(var(--n-400))", fontFamily: "var(--font-plex-mono), monospace", fontSize: 10.5 } as const;
  return (
    <svg viewBox="0 0 580 300" className="w-full" role="img" aria-label="A datasheet is read once and produces a symbol, a footprint, and files for KiCad, EAGLE and EasyEDA">
      {/* the part */}
      <rect x="14" y="100" width="122" height="84" rx="6" {...box} />
      {[0, 1, 2, 3].map((i) => (<g key={i}><rect x={26 + i * 27} y="86" width="12" height="16" rx="2" fill={gold} /><rect x={26 + i * 27} y="182" width="12" height="16" rx="2" fill={gold} /></g>))}
      <circle cx="30" cy="114" r="3" fill="rgb(var(--n-400))" />
      <text x="75" y="146" textAnchor="middle" {...label}>LM358</text>
      <text x="75" y="162" textAnchor="middle" {...faint}>datasheet.pdf</text>

      {/* trunk and branches */}
      {trace("M136 142 H186 V66 H236", 0.2)}
      {trace("M186 142 V226 H236", 0.5)}

      {/* symbol */}
      <rect x="236" y="26" width="132" height="80" rx="6" {...box} />
      <rect x="276" y="40" width="52" height="52" rx="2" fill="var(--cv-body)" stroke="var(--cv-body-line)" strokeWidth="1.5" />
      {[52, 66, 80].map((y) => (<g key={y}><line x1="262" y1={y} x2="276" y2={y} stroke="rgb(var(--ok-400))" strokeWidth="2" /><line x1="328" y1={y} x2="342" y2={y} stroke="rgb(var(--ok-400))" strokeWidth="2" /></g>))}
      <text x="302" y="120" textAnchor="middle" {...label}>Symbol</text>

      {/* footprint */}
      <rect x="236" y="186" width="132" height="80" rx="6" {...box} />
      {[0, 1, 2, 3].map((i) => (<g key={i}><rect x={262 + i * 22} y="204" width="11" height="16" rx="2" fill="rgb(var(--accent-500))" /><rect x={262 + i * 22} y="232" width="11" height="16" rx="2" fill="rgb(var(--accent-500))" /></g>))}
      <text x="302" y="282" textAnchor="middle" {...label}>Footprint</text>

      {/* exports */}
      {trace("M368 66 H400 V40 H428", 0.9)}
      {trace("M368 66 H400 V150 H428", 1.0)}
      {trace("M368 226 H400 V150 H428", 1.1)}
      {trace("M368 226 H400 V260 H428", 1.2)}
      {[["KiCad", 20, ".kicad_sym / _mod"], ["EAGLE / Fusion", 130, ".lbr"], ["EasyEDA", 240, ".json"]].map(([name, y, ext]) => (
        <g key={String(name)}>
          <rect x="428" y={y as number} width="140" height="42" rx="6" {...box} />
          <text x="442" y={(y as number) + 18} {...label}>{name}</text>
          <text x="442" y={(y as number) + 33} {...faint}>{ext}</text>
        </g>
      ))}
    </svg>
  );
}
