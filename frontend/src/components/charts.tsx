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
  const vmin = Math.min(0, ...vals), vmax = Math.max(0, ...vals);
  const ticks = niceTicks(vmin, vmax);
  const step = ticks.length > 1 ? ticks[1] - ticks[0] : 1;
  while (ticks[0] > vmin + 1e-9) ticks.unshift(+(ticks[0] - step).toFixed(10));
  while (ticks[ticks.length - 1] < vmax - 1e-9) ticks.push(+(ticks[ticks.length - 1] + step).toFixed(10));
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

/** Scatter of many runs (one point per run). Up to 3 series, fixed colour order, legend always shown for 2+ series,
 *  y zero line, nearest-point hover tooltip (hit radius larger than the mark). */
export type ScatterPoint = { x: number; y: number; tip: string; mark?: boolean };
export function ScatterChart({ series, height = 280, xDomain, fmtX = (v) => v.toFixed(2), fmtY = (v) => v.toFixed(2), xLabel, yLabel }: {
  series: { name: string; color: string; hollow?: boolean; points: ScatterPoint[] }[]; height?: number;
  xDomain?: [number, number]; fmtX?: (v: number) => string; fmtY?: (v: number) => string; xLabel: string; yLabel: string;
}) {
  const ref = useRef<SVGSVGElement>(null);
  const [hover, setHover] = useState<{ si: number; pi: number } | null>(null);
  const W = 640, H = height, m = { l: 52, r: 14, t: 12, b: 38 };
  const all = series.flatMap((s) => s.points).filter((p) => isFinite(p.x) && isFinite(p.y));
  if (!all.length) return <div className="muted">No trades in this period.</div>;
  const [x0, x1] = xDomain ?? [Math.min(...all.map((p) => p.x)), Math.max(...all.map((p) => p.x))];
  const ymin = Math.min(0, ...all.map((p) => p.y)), ymax = Math.max(0, ...all.map((p) => p.y));
  const yt = niceTicks(ymin, ymax, 5);
  const step = yt.length > 1 ? yt[1] - yt[0] : 1;
  const y0 = Math.min(yt[0], Math.floor(ymin / step) * step), y1 = Math.max(yt[yt.length - 1], Math.ceil(ymax / step) * step);
  if (y0 < yt[0]) yt.unshift(+(yt[0] - step).toFixed(10));
  const xt = niceTicks(x0, x1, 5).filter((v) => v >= x0 - 1e-9 && v <= x1 + 1e-9);
  const sx = (x: number) => m.l + ((x - x0) / Math.max(1e-9, x1 - x0)) * (W - m.l - m.r);
  const sy = (y: number) => m.t + (1 - (y - y0) / Math.max(1e-9, y1 - y0)) * (H - m.t - m.b);
  const onMove = (e: React.MouseEvent) => {
    const r = ref.current!.getBoundingClientRect();
    const px = ((e.clientX - r.left) / r.width) * W, py = ((e.clientY - r.top) / r.height) * H;
    let best: { si: number; pi: number } | null = null, bd = 14 * 14;
    series.forEach((s, si) => s.points.forEach((p, pi) => {
      const d2 = (sx(p.x) - px) ** 2 + (sy(p.y) - py) ** 2;
      if (d2 < bd) { bd = d2; best = { si, pi }; }
    }));
    setHover(best);
  };
  const hp = hover ? series[hover.si].points[hover.pi] : null;
  return (
    <div style={{ position: "relative" }}>
      {series.length > 1 && <div className="legend" style={{ display: "flex", gap: 16, fontSize: 12, marginBottom: 4 }}>
        {series.map((s) => <span key={s.name} style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
          <svg width="12" height="12"><circle cx="6" cy="6" r="4.5" fill={s.hollow ? "none" : s.color} stroke={s.color} strokeWidth={2} /></svg>
          <span className="secondary">{s.name}</span></span>)}
      </div>}
      <svg ref={ref} className="viz" viewBox={`0 0 ${W} ${H}`} width="100%" role="img" aria-label={`${yLabel} by ${xLabel}`}
           onMouseMove={onMove} onMouseLeave={() => setHover(null)}>
        {yt.map((t) => <g key={`y${t}`}><line className="gridline" x1={m.l} x2={W - m.r} y1={sy(t)} y2={sy(t)} />
          <text x={m.l - 6} y={sy(t) + 4} textAnchor="end">{fmtY(t)}</text></g>)}
        {xt.map((t) => <text key={`x${t}`} x={sx(t)} y={H - m.b + 15} textAnchor="middle">{fmtX(t)}</text>)}
        <line x1={m.l} x2={W - m.r} y1={sy(0)} y2={sy(0)} stroke="var(--text-muted)" strokeWidth={1} />
        <text x={(m.l + W - m.r) / 2} y={H - 4} textAnchor="middle">{xLabel}</text>
        <text x={12} y={m.t + (H - m.t - m.b) / 2} textAnchor="middle" transform={`rotate(-90 12 ${m.t + (H - m.t - m.b) / 2})`}>{yLabel}</text>
        {series.map((s, si) => s.points.map((p, pi) => (isFinite(p.x) && isFinite(p.y)) &&
          <circle key={`${si}-${pi}`} cx={sx(p.x)} cy={sy(p.y)} r={p.mark ? 6 : 4}
                  fill={s.hollow ? "none" : s.color} stroke={p.mark ? "var(--text-primary)" : s.color} strokeWidth={p.mark ? 2 : 1.5}
                  opacity={hover && (hover.si !== si || hover.pi !== pi) ? 0.45 : 0.85} />))}
        {hp && <circle cx={sx(hp.x)} cy={sy(hp.y)} r={7} fill="none" stroke="var(--text-primary)" strokeWidth={2} />}
      </svg>
      {hp && <div className="tooltip" style={{ left: `${(sx(hp.x) / W) * 100}%`, top: `${(sy(hp.y) / H) * 100}%`, transform: "translate(-50%, calc(-100% - 10px))", whiteSpace: "pre-line" }}>
        <b>{series[hover!.si].name}</b>{"\n"}{hp.tip}</div>}
    </div>
  );
}

/** Monte Carlo fan: 5–95% and 25–75% bands of cumulative $ after k trades, median line, zero line, hover readout. */
export function FanChart({ k, bands, height = 240, fmtY = (v) => `$${Math.round(v).toLocaleString()}` }: {
  k: number[]; bands: Record<string, number[]>; height?: number; fmtY?: (v: number) => string;
}) {
  const ref = useRef<SVGSVGElement>(null);
  const [hover, setHover] = useState<number | null>(null);
  if (!k.length || !bands["50"]) return <div className="muted">Not enough trades for a Monte Carlo fan.</div>;
  const W = 640, H = height, m = { l: 64, r: 12, t: 10, b: 30 };
  const all = [...bands["5"], ...bands["95"], 0];
  const yt = niceTicks(Math.min(...all), Math.max(...all), 5);
  const y0 = Math.min(yt[0], ...all), y1 = Math.max(yt[yt.length - 1], ...all);
  const sx = (x: number) => m.l + ((x - k[0]) / Math.max(1, k[k.length - 1] - k[0])) * (W - m.l - m.r);
  const sy = (y: number) => m.t + (1 - (y - y0) / Math.max(1e-9, y1 - y0)) * (H - m.t - m.b);
  const area = (lo: number[], hi: number[]) =>
    `M${k.map((x, i) => `${sx(x).toFixed(1)},${sy(hi[i]).toFixed(1)}`).join("L")}L${k.map((x, i) => `${sx(x).toFixed(1)},${sy(lo[i]).toFixed(1)}`).reverse().join("L")}Z`;
  const line = (v: number[]) => k.map((x, i) => `${i ? "L" : "M"}${sx(x).toFixed(1)},${sy(v[i]).toFixed(1)}`).join("");
  const onMove = (e: React.MouseEvent) => {
    const r = ref.current!.getBoundingClientRect();
    const px = ((e.clientX - r.left) / r.width) * W;
    let best = 0, bd = Infinity;
    k.forEach((x, i) => { const d = Math.abs(sx(x) - px); if (d < bd) { bd = d; best = i; } });
    setHover(best);
  };
  const swatch = (bg: string, h = 9) => <span style={{ display: "inline-block", width: 14, height: h, background: bg, marginRight: 6, verticalAlign: "middle" }} />;
  return (
    <div style={{ position: "relative" }}>
      <div style={{ display: "flex", gap: 14, fontSize: 12, marginBottom: 4 }}>
        <span className="secondary">{swatch("color-mix(in srgb, var(--series-1) 18%, transparent)")}5–95% of paths</span>
        <span className="secondary">{swatch("color-mix(in srgb, var(--series-1) 38%, transparent)")}25–75%</span>
        <span className="secondary">{swatch("var(--series-1)", 2)}median</span>
      </div>
      <svg ref={ref} className="viz" viewBox={`0 0 ${W} ${H}`} width="100%" role="img" aria-label="Monte Carlo equity fan"
           onMouseMove={onMove} onMouseLeave={() => setHover(null)}>
        {yt.map((t) => <g key={t}><line className="gridline" x1={m.l} x2={W - m.r} y1={sy(t)} y2={sy(t)} />
          <text x={m.l - 6} y={sy(t) + 4} textAnchor="end">{fmtY(t)}</text></g>)}
        <path d={area(bands["5"], bands["95"])} fill="color-mix(in srgb, var(--series-1) 18%, transparent)" />
        <path d={area(bands["25"], bands["75"])} fill="color-mix(in srgb, var(--series-1) 38%, transparent)" />
        <path d={line(bands["50"])} fill="none" stroke="var(--series-1)" strokeWidth={2} />
        <line x1={m.l} x2={W - m.r} y1={sy(0)} y2={sy(0)} stroke="var(--text-muted)" />
        <text x={m.l} y={H - 8}>trade 1</text><text x={W - m.r} y={H - 8} textAnchor="end">trade {k[k.length - 1]}</text>
        {hover != null && <line x1={sx(k[hover])} x2={sx(k[hover])} y1={m.t} y2={H - m.b} stroke="var(--text-muted)" strokeDasharray="3 3" />}
      </svg>
      {hover != null && <div className="tooltip" style={{ left: `${(sx(k[hover]) / W) * 100}%`, top: 0, transform: "translate(-50%, -100%)" }}>
        after {k[hover]} trades: median <b>{fmtY(bands["50"][hover])}</b> · 5% {fmtY(bands["5"][hover])} · 95% {fmtY(bands["95"][hover])}</div>}
    </div>
  );
}

/** Diverging heat table (blue = positive, red = negative, neutral at 0) for stop × target grids. Text stays in ink. */
export function HeatTable({ rows, cols, value, sub, rowLabel, colLabel, highlight, fmt = (v) => v.toFixed(2) }: {
  rows: (number | null)[]; cols: (number | null)[]; value: (r: number, c: number) => number | null;
  sub?: (r: number, c: number) => string; rowLabel: (v: number | null) => string; colLabel: (v: number | null) => string;
  highlight?: [number, number]; fmt?: (v: number) => string;
}) {
  const vals = rows.flatMap((_, i) => cols.map((__, j) => value(i, j))).filter((v): v is number => v != null && isFinite(v));
  const max = Math.max(1e-9, ...vals.map(Math.abs));
  const bg = (v: number | null) => v == null || !isFinite(v) ? "var(--surface-2)"
    : `color-mix(in srgb, ${v >= 0 ? "var(--series-1)" : "var(--series-neg)"} ${Math.round(12 + 48 * Math.min(1, Math.abs(v) / max))}%, var(--surface-1))`;
  return (
    <div className="table-wrap"><table>
      <thead><tr><th>stop ╲ target</th>{cols.map((c, j) => <th key={j} className="num">{colLabel(c)}</th>)}</tr></thead>
      <tbody>{rows.map((r, i) => <tr key={i}><th className="num">{rowLabel(r)}</th>
        {cols.map((_, j) => {
          const v = value(i, j);
          const hl = highlight && highlight[0] === i && highlight[1] === j;
          return <td key={j} className="num" style={{ background: bg(v), outline: hl ? "2px solid var(--text-primary)" : "none", outlineOffset: -2 }}
                     title={v == null ? "no trades" : `${rowLabel(r)} / ${colLabel(cols[j])}: ${fmt(v)}${sub ? " · " + sub(i, j) : ""}`}>
            <div style={{ fontWeight: 600 }}>{v == null ? "—" : fmt(v)}</div>{sub && <div className="muted" style={{ fontSize: 11 }}>{sub(i, j)}</div>}</td>;
        })}
      </tr>)}</tbody></table></div>
  );
}

/** Whole history on one time axis + Monte Carlo forecast fan to the end of 2026 (owner 2026-11-26). */
export function WholeChart({ whole, height = 300, fmtY = (v) => `$${Math.round(v).toLocaleString()}` }: {
  whole: { history: { t: string; y: number; p: string }[]; bounds: { t: string; label: string; key: string }[];
           forecast?: { t: string[]; bands: Record<string, number[]>; start: string; end: string } };
  height?: number; fmtY?: (v: number) => string;
}) {
  const ref = useRef<SVGSVGElement>(null);
  const [hover, setHover] = useState<{ x: number; text: string } | null>(null);
  const h = whole?.history ?? [];
  if (!h.length) return <div className="muted">No trades to draw.</div>;
  const f = whole.forecast;
  const ms = (t: string) => Date.parse(t);
  const xs = [...h.map((p) => ms(p.t)), ...(f ? f.t.map(ms) : [])];
  const ys = [...h.map((p) => p.y), 0, ...(f ? [...f.bands["5"], ...f.bands["95"]] : [])];
  const W = 760, H = height, m = { l: 66, r: 14, t: 18, b: 30 };
  const x0 = Math.min(...xs), x1 = Math.max(...xs);
  const yt = niceTicks(Math.min(...ys), Math.max(...ys), 5);
  const y0 = Math.min(yt[0], ...ys), y1 = Math.max(yt[yt.length - 1], ...ys);
  const sx = (x: number) => m.l + ((x - x0) / Math.max(1, x1 - x0)) * (W - m.l - m.r);
  const sy = (y: number) => m.t + (1 - (y - y0) / Math.max(1e-9, y1 - y0)) * (H - m.t - m.b);
  const valColor = "color-mix(in srgb, var(--series-1) 60%, var(--text-primary))";
  const color = (p: string) => p === "holdout" ? "var(--text-primary)" : p === "val" ? valColor : "var(--series-1)";
  const segs: { p: string; pts: { t: string; y: number }[] }[] = [];
  h.forEach((pt, i) => {
    const last = segs[segs.length - 1];
    if (!last || last.p !== pt.p) segs.push({ p: pt.p, pts: i ? [h[i - 1], pt] : [pt] }); else last.pts.push(pt);
  });
  const path = (pts: { t: string; y: number }[]) => pts.map((p, i) => `${i ? "L" : "M"}${sx(ms(p.t)).toFixed(1)},${sy(p.y).toFixed(1)}`).join("");
  const fx = f ? f.t.map(ms) : [];
  const area = (lo: number[], hi: number[]) =>
    `M${fx.map((x, i) => `${sx(x).toFixed(1)},${sy(hi[i]).toFixed(1)}`).join("L")}L${fx.map((x, i) => `${sx(x).toFixed(1)},${sy(lo[i]).toFixed(1)}`).reverse().join("L")}Z`;
  const years: number[] = [];
  for (let y = new Date(x0).getUTCFullYear() + 1; y <= new Date(x1).getUTCFullYear(); y++) years.push(y);
  const yearStep = years.length > 10 ? 2 : 1;
  const onMove = (e: React.MouseEvent) => {
    const r = ref.current!.getBoundingClientRect();
    const px = ((e.clientX - r.left) / r.width) * W;
    const xv = x0 + ((px - m.l) / (W - m.l - m.r)) * (x1 - x0);
    if (f && xv > fx[0]) {
      let j = 0; fx.forEach((x, i) => { if (Math.abs(x - xv) < Math.abs(fx[j] - xv)) j = i; });
      setHover({ x: sx(fx[j]), text: `${f.t[j]} · forecast median ${fmtY(f.bands["50"][j])} (5%: ${fmtY(f.bands["5"][j])}, 95%: ${fmtY(f.bands["95"][j])})` });
    } else {
      let j = 0; h.forEach((p, i) => { if (Math.abs(ms(p.t) - xv) < Math.abs(ms(h[j].t) - xv)) j = i; });
      const per = h[j].p === "dev" ? "develop" : h[j].p === "val" ? "validate" : h[j].p;
      setHover({ x: sx(ms(h[j].t)), text: `${h[j].t} · ${fmtY(h[j].y)} (${per})` });
    }
  };
  const sw = (bg: string, hh = 9) => <span style={{ display: "inline-block", width: 14, height: hh, background: bg, marginRight: 6, verticalAlign: "middle" }} />;
  return (
    <div>
      <div style={{ display: "flex", flexWrap: "wrap", gap: 14, fontSize: 12, marginBottom: 4 }}>
        <span className="secondary">{sw("var(--series-1)", 2)}develop</span>
        <span className="secondary">{sw(valColor, 2)}validate</span>
        {h.some((p) => p.p === "holdout") && <span className="secondary">{sw("var(--text-primary)", 2)}holdout (actual)</span>}
        {f && <><span className="secondary">{sw("color-mix(in srgb, var(--series-1) 16%, transparent)")}forecast 5–95%</span>
          <span className="secondary">{sw("color-mix(in srgb, var(--series-1) 34%, transparent)")}25–75%</span>
          <span className="secondary">{sw("var(--text-muted)", 2)}forecast median</span></>}
      </div>
      <svg ref={ref} className="viz" viewBox={`0 0 ${W} ${H}`} width="100%" role="img" aria-label="Whole-history equity with forecast"
           onMouseMove={onMove} onMouseLeave={() => setHover(null)}>
        {yt.map((t) => <g key={t}><line className="gridline" x1={m.l} x2={W - m.r} y1={sy(t)} y2={sy(t)} />
          <text x={m.l - 6} y={sy(t) + 4} textAnchor="end">{fmtY(t)}</text></g>)}
        {years.filter((_, i) => i % yearStep === 0).map((y) => <text key={y} x={sx(Date.UTC(y, 0, 1))} y={H - 8} textAnchor="middle">{y}</text>)}
        <line x1={m.l} x2={W - m.r} y1={sy(0)} y2={sy(0)} stroke="var(--text-muted)" />
        {whole.bounds.slice(1).map((b) => <g key={b.key}>
          <line x1={sx(ms(b.t))} x2={sx(ms(b.t))} y1={m.t} y2={H - m.b} stroke="var(--text-muted)" strokeDasharray="4 4" />
          <text x={sx(ms(b.t)) + 4} y={m.t + 2} fontSize={11}>{b.key === "val" ? "validate →" : b.key === "holdout" ? "holdout →" : b.label}</text></g>)}
        {f && <>
          <line x1={sx(fx[0])} x2={sx(fx[0])} y1={m.t} y2={H - m.b} stroke="var(--text-muted)" strokeDasharray="2 3" />
          <text x={sx(fx[0]) + 4} y={H - m.b - 6} fontSize={11}>forecast →</text>
          <path d={area(f.bands["5"], f.bands["95"])} fill="color-mix(in srgb, var(--series-1) 16%, transparent)" />
          <path d={area(f.bands["25"], f.bands["75"])} fill="color-mix(in srgb, var(--series-1) 34%, transparent)" />
          <path d={fx.map((x, i) => `${i ? "L" : "M"}${sx(x).toFixed(1)},${sy(f.bands["50"][i]).toFixed(1)}`).join("")}
                fill="none" stroke="var(--text-muted)" strokeWidth={2} strokeDasharray="6 4" />
        </>}
        {segs.map((s, i) => <path key={i} d={path(s.pts)} fill="none" stroke={color(s.p)} strokeWidth={2} strokeLinejoin="round" />)}
        {hover && <line x1={hover.x} x2={hover.x} y1={m.t} y2={H - m.b} stroke="var(--text-muted)" strokeDasharray="3 3" />}
      </svg>
      <div className="muted" style={{ fontSize: 12, minHeight: 16 }}>{hover ? hover.text : "Hover the chart for dates and values."}</div>
    </div>
  );
}
