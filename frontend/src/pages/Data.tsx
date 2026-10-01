import { useState } from "react";
import { api } from "../api";
import { Err, Json, useApi } from "../components/ui";

export default function Data() {
  const { data, error, reload } = useApi<any[]>("/api/datasets");
  const [sel, setSel] = useState<string | null>(null);
  const { data: det, loading } = useApi(sel ? `/api/datasets/${sel}/detectors` : null);
  const [msg, setMsg] = useState<string | null>(null);
  async function upload(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    try { const r = await api.upload("/api/datasets", new FormData(e.currentTarget)); setMsg(r.created ? `Imported ${r.dataset.rows} bars` : "Already imported"); reload(); }
    catch (err: any) { setMsg(err.message); }
  }
  return (
    <>
      <div className="page-head"><div><h1>Market Data</h1><div className="muted">Independent OHLCV. The only source of statistical evidence.</div></div></div>
      <Err e={error} />
      <form className="card filters" onSubmit={upload}>
        <label>CSV / JSON<input type="file" name="file" accept=".csv,.json,.txt" required /></label>
        <label>Symbol<input name="symbol" defaultValue="XAUUSD" size={8} required /></label>
        <label>Timeframe<input name="timeframe" defaultValue="5m" size={5} required /></label>
        <label>Source timezone<input name="tz" defaultValue="UTC" size={16} /></label>
        <label>Time column (optional)<input name="time_col" size={10} /></label>
        <button className="primary">Import</button>{msg && <span className="secondary">{msg}</span>}
      </form>
      <div className="card table-wrap"><table>
        <thead><tr><th>Dataset</th><th>Symbol</th><th>TF</th><th className="num">Bars</th><th>Range (UTC)</th><th>Quality</th><th></th></tr></thead>
        <tbody>{(data ?? []).map((d) => <tr key={d.id} className={sel === d.id ? "selected" : ""}><td className="mono">{d.id}<div className="muted">{d.source}</div></td><td>{d.symbol}</td><td>{d.timeframe}</td>
          <td className="num">{d.rows}</td><td className="mono" style={{ fontSize: 12 }}>{d.start?.slice(0, 16)} → {d.end?.slice(0, 16)}</td>
          <td className="mono muted" style={{ fontSize: 11 }}>gaps&gt;1bar {d.quality.gaps_over_1_bar} · dupes {d.quality.duplicates_removed} · bad {d.quality.inconsistent_bars_removed}{d.quality.warning ? ` · ⚠ ${d.quality.warning}` : ""}</td>
          <td><button onClick={() => setSel(d.id)}>Detectors</button></td></tr>)}</tbody></table></div>
      {loading && <div className="muted">Running detectors…</div>}
      {det && <div className="card"><h2>Historical event reconstruction · detectors v{det.detector_version}</h2>
        <div className="grid g2"><Json v={det.counts} /><div><h3>Most recent sweeps</h3>
          <table><tbody>{det.recent.sweeps.slice(-12).reverse().map((e: any, i: number) => <tr key={i}><td className="mono">{e.t.slice(0, 16)}</td><td>{e.direction}</td>
            <td>{e.pools.join(",")}</td><td className="num">{e.level.toFixed(2)}</td></tr>)}</tbody></table></div></div></div>}
    </>
  );
}
