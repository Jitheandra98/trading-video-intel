// Inline-SVG charts. Colors come from CSS tokens (validated reference palette, light + dark steps).
// One axis per chart; thin marks; hover tooltip on every chart; direct labels kept selective.
import { useRef, useState } from "react";

type Pt = { x: number; y: number; label?: string };

function niceTicks(min: number, max: number, n = 4): number[] {
  if (min === max) { min -= 1; max += 1; }
  const step0 = (max - min) / n;
  const mag = Math.pow(10, Math.floor(Math.log10(step0)));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= step0) ?? step0;
  const out: number[] = [];
  for (let v = Math.ceil(min / step) * step; v <= max + 1e-9; v += step) out.push(+v.toFixed(10));
  return out;
}

/** Line chart with crosshair + tooltip (e.g. cumulative R equity curve). */
export function LineChart({ points, height = 220, yLabel, fmtY = (v: number) => v.toFixed(2), zeroLine = true }: {
  points: Pt[]; height?: number; yLabel?: string; fmtY?: (v: number) => string; zeroLine?: boolean;
}) {
  const ref = useRef<SVGSVGElement>(null);
  const [hover, setHover] = useState<number | null>(null);
  const W = 640, H = height, m = { l: 44, r: 12, t: 10, b: 24 };
  if (!points.length) return <div className="muted">No data.</div>;
  const xs = points.map((p) => p.x), ys = points.map((p) => p.y);
  const xmin = Math.min(...xs), xmax = Math.max(...xs);
  const ymin = Math.min(0, ...ys), ymax = Math.max(0, ...ys);
  const ticks = niceTicks(ymin, ymax);
  const y0 = Math.min(ticks[0], ymin), y1 = Math.max(ticks[ticks.length - 1], ymax);
  const sx = (x: number) => m.l + ((x - xmin) / Math.max(1e-9, xmax - xmin)) * (W - m.l - m.r);
  const sy = (y: number) => m.t + (1 - (y - y0) / Math.max(1e-9, y1 - y0)) * (H - m.t - m.b);
  const d = points.map((p, i) => `${i ? "L" : "M"}${sx(p.x).toFixed(1)},${sy(p.y).toFixed(1)}`).join("");
  const onMove = (e: React.MouseEvent) => {
    const r = ref.current!.getBoundingClientRect();
    const px = ((e.clientX - r.left) / r.width) * W;
    let best = 0, bd = Infinity;
    points.forEach((p, i) => { const dd = Math.abs(sx(p.x) - px); if (dd < bd) { bd = dd; best = i; } });
    setHover(best);
  };
  const hp = hover != null ? points[hover] : null;
  return (
    <div style={{ position: "relative" }}>
      <svg ref={ref} className="viz" viewBox={`0 0 ${W} ${H}`} width="100%" role="img" aria-label={yLabel}
           onMouseMove={onMove} onMouseLeave={() => setHover(null)}>
        {ticks.map((t) => (
          <g key={t}><line className="gridline" x1={m.l} x2={W - m.r} y1={sy(t)} y2={sy(t)} />
            <text x={m.l - 6} y={sy(t) + 4} textAnchor="end">{fmtY(t)}</text></g>
        ))}
        {zeroLine && <line x1={m.l} x2={W - m.r} y1={sy(0)} y2={sy(0)} stroke="var(--text-muted)" strokeWidth={1} />}
        <path d={d} fill="none" stroke="var(--series-1)" strokeWidth={2} strokeLinejoin="round" />
        {hp && <>
          <line x1={sx(hp.x)} x2={sx(hp.x)} y1={m.t} y2={H - m.b} stroke="var(--text-muted)" strokeDasharray="3 3" />
          <circle cx={sx(hp.x)} cy={sy(hp.y)} r={4.5} fill="var(--series-1)" stroke="var(--surface-1)" strokeWidth={2} />
        </>}
        <text x={m.l} y={H - 6}>{points[0].label ?? xmin}</text>
        <text x={W - m.r} y={H - 6} textAnchor="end">{points[points.length - 1].label ?? xmax}</text>
      </svg>
      {hp && <div className="tooltip" style={{ left: `${(sx(hp.x) / W) * 100}%`, top: 0, transform: "translate(-50%, -100%)" }}>
        {hp.label ?? `#${hp.x}`}: <b>{fmtY(hp.y)}</b>{yLabel ? ` ${yLabel}` : ""}</div>}
    </div>
  );
}

/** Vertical bars with signed values (blue >= 0, red < 0) — diverging encoding with a zero baseline. */
export function SignedBars({ data, height = 200, fmt = (v: number) => v.toFixed(2), highlight, note }: {
  data: { label: string; value: number | null; n?: number }[]; height?: number; fmt?: (v: number) => string;
  highlight?: string; note?: string;
}) {
  const [hover, setHover] = useState<number | null>(null);
  const W = 640, H = height, m = { l: 44, r: 10, t: 12, b: 34 };
  const vals = data.map((d) => d.value ?? 0);
  const ticks = niceTicks(Math.min(0, ...vals), Math.max(0, ...vals));
  const y0 = ticks[0], y1 = ticks[ticks.length - 1];
  const sy = (y: number) => m.t + (1 - (y - y0) / Math.max(1e-9, y1 - y0)) * (H - m.t - m.b);
  const bw = (W - m.l - m.r) / Math.max(1, data.length);
  return (
    <div style={{ position: "relative" }}>
      <svg className="viz" viewBox={`0 0 ${W} ${H}`} width="100%" role="img" aria-label={note}>
        {ticks.map((t) => <g key={t}><line className="gridline" x1={m.l} x2={W - m.r} y1={sy(t)} y2={sy(t)} />
          <text x={m.l - 6} y={sy(t) + 4} textAnchor="end">{fmt(t)}</text></g>)}
        {data.map((d, i) => {
          const v = d.value;
          const x = m.l + i * bw + 2;
          const w = Math.max(2, bw - 4);
          if (v == null) return <text key={i} x={x + w / 2} y={sy(0) - 4} textAnchor="middle">n/a</text>;
          const ytop = sy(Math.max(0, v)), ybot = sy(Math.min(0, v));
          return (
            <g key={i} onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)}>
              <rect x={m.l + i * bw} y={m.t} width={bw} height={H - m.t - m.b} fill="transparent" />
              <rect x={x} y={ytop} width={w} height={Math.max(1, ybot - ytop)} rx={3}
                    fill={v >= 0 ? "var(--series-1)" : "var(--series-neg)"} opacity={hover == null || hover === i ? 1 : 0.55}
                    stroke={d.label === highlight ? "var(--text-primary)" : "none"} strokeWidth={1.5} />
              <text x={x + w / 2} y={H - m.b + 14} textAnchor="middle">{d.label}</text>
              {d.n != null && <text x={x + w / 2} y={H - m.b + 27} textAnchor="middle">n={d.n}</text>}
            </g>
          );
        })}
        <line x1={m.l} x2={W - m.r} y1={sy(0)} y2={sy(0)} stroke="var(--text-muted)" />
      </svg>
      {hover != null && <div className="tooltip" style={{ left: `${((m.l + (hover + 0.5) * bw) / W) * 100}%`, top: 0, transform: "translate(-50%, -100%)" }}>
        {data[hover].label}: <b>{data[hover].value == null ? "n/a" : fmt(data[hover].value!)}</b>{data[hover].n != null ? ` (n=${data[hover].n})` : ""}</div>}
    </div>
  );
}

/** Horizontal funnel (ordinal single-hue ramp), labels in text ink. */
export function Funnel({ rows }: { rows: { stage: string; count: number }[] }) {
  const [hover, setHover] = useState<number | null>(null);
  const max = Math.max(1, ...rows.map((r) => r.count));
  const ramp = ["--ord-1", "--ord-2", "--ord-3", "--ord-4", "--ord-5"];
  return (
    <div>
      {rows.map((r, i) => (
        <div key={i} style={{ display: "grid", gridTemplateColumns: "minmax(0, 42%) minmax(60px, 1fr) 70px", gap: 8, alignItems: "center", margin: "4px 0" }}
             onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)} title={`${r.stage}: ${r.count}`}>
          <div className="secondary" style={{ fontSize: 12.5 }}>{r.stage}</div>
          <div style={{ background: "var(--surface-2)", borderRadius: 4, height: 14 }}>
            <div style={{ width: `${(r.count / max) * 100}%`, minWidth: r.count ? 3 : 0, height: "100%", borderRadius: 4,
              background: `var(${ramp[Math.min(i, ramp.length - 1)]})`, outline: hover === i ? "1px solid var(--text-primary)" : "none" }} />
          </div>
          <div className="num mono" style={{ textAlign: "right" }}>{r.count}{i > 0 && rows[i - 1].count ? <span className="muted"> {Math.round((r.count / rows[i - 1].count) * 100)}%</span> : null}</div>
        </div>
      ))}
    </div>
  );
}

/** Video timeline: event markers at their timestamps; click seeks. */
export function Timeline({ duration, items, current, onSeek }: {
  duration: number; current?: number; onSeek: (t: number) => void;
  items: { t: number; label: string; dir?: string | null; kind: "event" | "claim" | "frame"; conf?: number }[];
}) {
  const [hover, setHover] = useState<number | null>(null);
  const W = 1000, H = 64;
  const sx = (t: number) => 8 + (t / Math.max(1, duration)) * (W - 16);
  const rows: Record<string, number> = { frame: 52, event: 26, claim: 10 };
  return (
    <div style={{ position: "relative" }}>
      <svg className="viz" viewBox={`0 0 ${W} ${H}`} width="100%" style={{ cursor: "pointer" }}
           onClick={(e) => { const r = (e.currentTarget as SVGSVGElement).getBoundingClientRect(); onSeek(((e.clientX - r.left) / r.width * W - 8) / (W - 16) * duration); }}>
        <line x1={8} x2={W - 8} y1={40} y2={40} stroke="var(--border)" strokeWidth={2} />
        {items.map((it, i) => {
          const color = it.kind === "frame" ? "var(--text-muted)" : it.dir && /BEAR|BUY_SIDE/.test(it.dir) ? "var(--series-neg)" : "var(--series-1)";
          return (
            <g key={i} onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)}
               onClick={(e) => { e.stopPropagation(); onSeek(it.t); }}>
              <rect x={sx(it.t) - 6} y={rows[it.kind] - 8} width={12} height={16} fill="transparent" />
              {it.kind === "claim" ? <rect x={sx(it.t) - 4} y={rows.claim - 4} width={8} height={8} rx={2} fill="none" stroke="var(--series-1)" strokeWidth={2} />
                : it.kind === "frame" ? <line x1={sx(it.t)} x2={sx(it.t)} y1={46} y2={58} stroke={color} strokeWidth={1.5} />
                : <circle cx={sx(it.t)} cy={rows.event} r={5} fill={color} stroke="var(--surface-1)" strokeWidth={2} />}
            </g>
          );
        })}
        {current != null && <line x1={sx(current)} x2={sx(current)} y1={2} y2={H - 2} stroke="var(--text-primary)" strokeWidth={1.5} />}
      </svg>
      {hover != null && <div className="tooltip" style={{ left: `${(sx(items[hover].t) / W) * 100}%`, top: -4, transform: "translate(-50%, -100%)" }}>
        {items[hover].label}{items[hover].conf != null ? ` · conf ${items[hover].conf!.toFixed(2)}` : ""}</div>}
      <div className="muted" style={{ fontSize: 11.5, display: "flex", gap: 14 }}>
        <span>□ rule/claim</span><span><span className="dir-bull">●</span> event (bullish / sell-side swept)</span>
        <span><span className="dir-bear">●</span> event (bearish / buy-side swept)</span><span>| sampled frame</span>
      </div>
    </div>
  );
}
