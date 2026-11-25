import { useState } from "react";
import { api, fmtPct } from "../api";
import { ScatterChart } from "../components/charts";

type Stat = { n: number | null; net_r: number | null; gross_r: number | null; win: number | null; tgt: number | null; pf: number | null; usd: number | null };
type Draw = { s: number; k: number; reference: boolean; rule?: Record<string, Stat>; twin?: Record<string, Stat> };
type Json = any; // eslint-disable-line @typescript-eslint/no-explicit-any

const r3 = (v: number | null | undefined) => (v == null ? "—" : `${v >= 0 ? "+" : ""}${v.toFixed(3)} R`);
const usd = (v: number | null | undefined) => (v == null ? "—" : `${v >= 0 ? "+" : "−"}$${Math.abs(v).toFixed(2)}`);

function NumIn({ label, v, set, step = 0.05, w = 70 }: { label: string; v: number; set: (x: number) => void; step?: number; w?: number }) {
  return <label>{label}<input type="number" step={step} value={v} onChange={(e) => set(parseFloat(e.target.value))} style={{ width: w }} /></label>;
}

/** Keep the rule's entries, randomise stop and take-profit, compare with random-time twins (Study 012 method). */
export function RandomExitsPanel({ hypothesisId, datasets }: { hypothesisId: string; datasets: Json[] }) {
  const preferred = datasets.find((d) => d.symbol === "XAUUSD" && d.timeframe === "1h" && d.rows > 50000) ?? datasets[0];
  const [dataset, setDataset] = useState("");
  const [draws, setDraws] = useState(200);
  const [sMin, setSMin] = useState(0.25), [sMax, setSMax] = useState(4);
  const [kMin, setKMin] = useState(0.25), [kMax, setKMax] = useState(6);
  const [cost, setCost] = useState(0.25);
  const [direction, setDirection] = useState("long");
  const [per, setPer] = useState("dev");
  const [res, setRes] = useState<Json>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  async function run() {
    setBusy(true); setErr(null);
    try {
      setRes(await api.post(`/api/hypotheses/${hypothesisId}/random-exits`, {
        dataset_id: dataset || preferred?.id, draws, s_min: sMin, s_max: sMax, k_min: kMin, k_max: kMax, cost, direction }));
    } catch (e: Json) { setErr(e.message); } finally { setBusy(false); }
  }

  const rows: Draw[] = res?.draws ?? [];
  const rnd = rows.filter((d) => !d.reference);
  const sm = res?.summary?.[per];
  const pt = (d: Draw, who: "rule" | "twin") => {
    const st = d[who]?.[per];
    return st && st.n ? { x: st.win ?? NaN, y: st.net_r ?? NaN, mark: d.reference,
      tip: `stop ${d.s.toFixed(2)} ATR · target ${d.k.toFixed(2)}× stop${d.reference ? " (reference 1 ATR / 2R)" : ""}\n` +
           `${st.n} trades · win ${fmtPct(st.win)} · ${r3(st.net_r)} · ${usd(st.usd)}/trade` } : null;
  };
  const series = res ? [
    { name: "This rule", color: "var(--series-1)", points: rows.map((d) => pt(d, "rule")).filter(Boolean) as Json[] },
    { name: "Random-time twin (same exits)", color: "var(--text-muted)", hollow: true, points: rows.map((d) => pt(d, "twin")).filter(Boolean) as Json[] },
  ] : [];
  const periodN = res?.periods?.find((p: Json) => p.key === per)?.n ?? 0;

  return (
    <div className="card">
      <h2>Random stop &amp; take-profit test</h2>
      <p className="muted" style={{ marginTop: 0 }}>
        Keeps this rule's entries exactly as they are and gives every trade many random exits: stop = a random multiple of ATR,
        take-profit = a random multiple of the stop. Each trade also gets a <b>random-time twin</b> with the same exits (same direction,
        same New York clock time, another day within ±30 days). If the entries carry real information, the blue dots sit above the grey ones.
      </p>
      <div className="filters">
        <label>Data<select value={dataset || preferred?.id || ""} onChange={(e) => setDataset(e.target.value)}>
          {datasets.map((d) => <option key={d.id} value={d.id}>{d.symbol} {d.timeframe} · {d.rows} bars</option>)}</select></label>
        <NumIn label="Random exits" v={draws} set={setDraws} step={50} />
        <NumIn label="Stop min (× ATR)" v={sMin} set={setSMin} />
        <NumIn label="Stop max (× ATR)" v={sMax} set={setSMax} step={0.25} />
        <NumIn label="Target min (× stop)" v={kMin} set={setKMin} />
        <NumIn label="Target max (× stop)" v={kMax} set={setKMax} step={0.25} />
        <NumIn label="Cost / round trip (pts)" v={cost} set={setCost} />
        <label>If no direction<select value={direction} onChange={(e) => setDirection(e.target.value)}>
          <option value="long">test long</option><option value="short">test short</option></select></label>
        <button className="primary" disabled={busy || !datasets.length} onClick={run}>{busy ? "Running…" : "Run random exits"}</button>
      </div>
      <div className="muted" style={{ fontSize: 12 }}>Cost is in gold points per round trip: 0.25 pt = $2.50 on 1 MGC. A large dataset can take up to a minute the first time.</div>
      {err && <div className="notice">{err}</div>}
      {res && <>
        <div className="muted" style={{ fontSize: 12, margin: "10px 0 4px" }}>{res.rule_kind} · {res.dataset.symbol} {res.dataset.timeframe} · {res.spec}</div>
        <div className="notice">{res.note}</div>
        <div className="filters">
          {res.periods.map((p: Json) => <button key={p.key} className={per === p.key ? "primary" : ""} onClick={() => setPer(p.key)}>{p.label} · {p.n} trades</button>)}
        </div>
        {periodN === 0 ? <div className="muted">This rule never triggered in this period.</div> : <>
          {sm && <p style={{ margin: "4px 0 10px" }}>
            <b>{fmtPct(sm.share_profitable, 0)}</b> of the {rnd.length} random exits made money after costs
            {sm.twin_share_profitable != null && <> (random-time twins: {fmtPct(sm.twin_share_profitable, 0)})</>}.
            {sm.win_range && <> The win rate moved from {fmtPct(sm.win_range[0], 0)} to {fmtPct(sm.win_range[1], 0)},</>} while the typical exit
            returned <b>{r3(sm.median_net_r)}</b> ({usd(sm.median_usd)} per trade on 1 MGC).
            {sm.entry_value_r != null && <> Before costs, the rule's entries did {Math.abs(sm.entry_value_r).toFixed(3)} R per trade {sm.entry_value_r >= 0 ? "better" : "worse"} than their random-time twins.</>}
            {res.own_exit?.[per]?.n ? <> The rule's own exit: {r3(res.own_exit[per].net_r)} ({usd(res.own_exit[per].usd)} per trade).</> : null}
          </p>}
          <ScatterChart series={series} xDomain={[0, 1]} fmtX={(v) => `${Math.round(v * 100)}%`} fmtY={(v) => v.toFixed(2)}
                        xLabel="win rate (trades that made money)" yLabel="average result per trade (R, after cost)" />
          <div className="muted" style={{ fontSize: 11.5 }}>One dot per random exit. The outlined dot is the 1 ATR / 2R reference exit.</div>
        </>}
        {res.summary?.best_dev_exits?.length > 0 && <>
          <h3 style={{ marginTop: 14 }}>The 5 best exits on {res.periods[0].label} — and what they did next</h3>
          <div className="table-wrap"><table>
            <thead><tr><th className="num">Stop (× ATR)</th><th className="num">Target (× stop)</th><th className="num">{res.periods[0].label}: trades · win</th>
              <th className="num">result</th><th className="num">{res.periods[1].label}: result</th><th className="num">twin, same exit</th></tr></thead>
            <tbody>{res.summary.best_dev_exits.map((d: Draw, i: number) => <tr key={i}>
              <td className="num">{d.s.toFixed(2)}</td><td className="num">{d.k.toFixed(2)}</td>
              <td className="num">{d.rule?.dev?.n ?? 0} · {fmtPct(d.rule?.dev?.win ?? null, 0)}</td>
              <td className="num">{r3(d.rule?.dev?.net_r)} <span className="muted">{usd(d.rule?.dev?.usd)}</span></td>
              <td className="num">{r3(d.rule?.val?.net_r)} <span className="muted">{usd(d.rule?.val?.usd)}</span></td>
              <td className="num">{r3(d.twin?.val?.net_r)}</td></tr>)}</tbody>
          </table></div>
          <div className="muted" style={{ fontSize: 11.5 }}>The best of many random exits always looks good on the period it was picked from. The column on the right of it is the honest test.</div>
        </>}
        <details style={{ marginTop: 10 }}><summary className="muted">All {rows.length} exits as a table</summary>
          <div className="table-wrap"><table><thead><tr><th className="num">Stop</th><th className="num">Target</th>
            {res.periods.map((p: Json) => <th key={p.key} className="num">{p.label}: win · result</th>)}<th className="num">twin ({res.periods[0].label})</th></tr></thead>
            <tbody>{rows.map((d, i) => <tr key={i}><td className="num">{d.s.toFixed(2)}{d.reference ? " (ref)" : ""}</td><td className="num">{d.k.toFixed(2)}</td>
              {res.periods.map((p: Json) => <td key={p.key} className="num">{fmtPct(d.rule?.[p.key]?.win ?? null, 0)} · {r3(d.rule?.[p.key]?.net_r)}</td>)}
              <td className="num">{r3(d.twin?.dev?.net_r)}</td></tr>)}</tbody></table></div>
        </details>
      </>}
    </div>
  );
}
