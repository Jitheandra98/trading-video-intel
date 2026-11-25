import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api";
import { Err, Json, useApi } from "../components/ui";

const CLASS_LABEL: Record<string, string> = { fx: "Forex", metal: "Metals", index: "Indices", energy: "Energy", crypto: "Crypto", etf: "ETFs", stock: "Stocks" };

/** The free multi-market universe: status per market + download/update buttons (background jobs). */
function Markets() {
  const { data, error, reload } = useApi<any[]>("/api/markets");
  const [jobs, setJobs] = useState<Record<string, any>>({});
  useEffect(() => {
    const running = Object.entries(jobs).filter(([, j]) => j.state === "queued" || j.state === "running");
    if (!running.length) return;
    const t = setInterval(async () => {
      const next = { ...jobs };
      for (const [sym, j] of running) {
        try { next[sym] = { ...(await api.get(`/api/lab/jobs/${j.job_id}`)), job_id: j.job_id }; } catch { /* server restarted */ }
      }
      setJobs(next);
      if (Object.values(next).every((j: any) => j.state !== "running" && j.state !== "queued")) reload();
    }, 3000);
    return () => clearInterval(t);
  }, [jobs]); // eslint-disable-line react-hooks/exhaustive-deps
  async function get(sym: string) {
    try { const r = await api.post(`/api/markets/${sym}/ingest`, {}); setJobs({ ...jobs, [sym]: { state: "queued", job_id: r.job_id } }); }
    catch (e: any) { setJobs({ ...jobs, [sym]: { state: "error", error: e.message } }); }
  }
  const groups = (data ?? []).reduce((acc: Record<string, any[]>, m) => { (acc[m.asset_class] ??= []).push(m); return acc; }, {});
  return (
    <div className="card">
      <h2>Markets (free data)</h2>
      <div className="muted" style={{ fontSize: 12.5, marginBottom: 8 }}>
        Forex, metals, index CFDs, oil and the dollar index from HistData (1-minute since 2012); Bitcoin and Ether from Binance's
        public archive (1-minute since 2017); stocks and ETFs from Yahoo (daily — free intraday stock history is only ~60 days).
        Each market is stored once as compressed 1-minute (or daily) bars; 5m / 15m / 1h / 4h are built from it. Every market
        appears in the Strategy Lab.</div>
      <Err e={error} />
      {Object.entries(groups).map(([cls, ms]) => <div key={cls} style={{ marginBottom: 10 }}>
        <h3>{CLASS_LABEL[cls] ?? cls}</h3>
        <div className="table-wrap"><table>
          <thead><tr><th>Market</th><th>Trades as</th><th>Data</th><th>Status</th><th></th></tr></thead>
          <tbody>{ms.map((m: any) => { const j = jobs[m.symbol]; return <tr key={m.symbol}>
            <td><b>{m.symbol}</b> <span className="muted" style={{ fontSize: 11.5 }}>{m.source.replace("_", " ")}</span></td>
            <td className="secondary" style={{ fontSize: 12.5 }}>{m.instrument_name}</td>
            <td style={{ fontSize: 12.5 }}>{m.in_lake ? <>{m.datasets.map((d: any) => <Link key={d.id} to={`/lab?dataset=${d.id}`} style={{ marginRight: 6 }}>{d.timeframe}</Link>)}
              <span className="muted">{m.datasets[0]?.start?.slice(0, 4)}–{m.datasets[0]?.end?.slice(0, 4)} · {m.mb} MB</span></> : <span className="muted">not downloaded</span>}</td>
            <td style={{ fontSize: 12.5 }}>{j ? (j.state === "error" ? <span style={{ color: "var(--bad)" }}>✕ {j.error}</span>
              : j.state === "done" ? <span style={{ color: "var(--good)" }}>✓ updated</span> : <span className="muted">{j.state}… {j.log?.slice(-1)[0] ?? ""}</span>)
              : m.in_lake ? <span style={{ color: "var(--good)" }}>✓ ready</span> : ""}</td>
            <td><button disabled={j && (j.state === "running" || j.state === "queued")} onClick={() => get(m.symbol)}>{m.in_lake ? "Update" : "Download"}</button></td>
          </tr>; })}</tbody></table></div></div>)}
    </div>
  );
}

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
      <Markets />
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
          <td className="mono muted" style={{ fontSize: 11 }}>{d.storage === "lake" ? `market lake · ${d.quality.asset_class ?? ""} · built from ${d.quality.base ?? "1m"} bars`
            : <>gaps&gt;1bar {d.quality.gaps_over_1_bar} · dupes {d.quality.duplicates_removed} · bad {d.quality.inconsistent_bars_removed}{d.quality.warning ? ` · ⚠ ${d.quality.warning}` : ""}</>}</td>
          <td><button onClick={() => setSel(d.id)}>Detectors</button></td></tr>)}</tbody></table></div>
      {loading && <div className="muted">Running detectors…</div>}
      {det && <div className="card"><h2>Historical event reconstruction · detectors v{det.detector_version}</h2>
        <div className="grid g2"><Json v={det.counts} /><div><h3>Most recent sweeps</h3>
          <table><tbody>{det.recent.sweeps.slice(-12).reverse().map((e: any, i: number) => <tr key={i}><td className="mono">{e.t.slice(0, 16)}</td><td>{e.direction}</td>
            <td>{e.pools.join(",")}</td><td className="num">{e.level.toFixed(2)}</td></tr>)}</tbody></table></div></div></div>}
    </>
  );
}
