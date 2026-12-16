import { useState } from "react";
import { api } from "../api";
import { Err, useApi } from "../components/ui";

type Json = any; // eslint-disable-line @typescript-eslint/no-explicit-any

const NAMES: Record<string, string> = {
  idea: "Idea", tested: "Tested", tuned: "Tuned", walk_forward: "Survived walk-forward", beats_random: "Beats random",
  holdout: "Passed holdout", paper: "Paper trading",
};

export default function Pipeline() {
  const { data, error, reload } = useApi<Json>("/api/lab/pipeline");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  async function scan() {
    setBusy(true); setErr(null);
    try { const r = await api.post("/api/lab/paper/scan", {}); setMsg(JSON.stringify(r.scan)); reload(); }
    catch (e: Json) { setErr(e.message); } finally { setBusy(false); }
  }
  const stages: string[] = data?.stages ?? [];
  return <>
    <div className="page-head"><div><h1>Candidate pipeline</h1>
      <div className="muted">From idea to paper trading. A candidate moves forward only when it meets the bar written for the next stage
        <i> before</i> the test runs. Research only — nothing here places an order.</div></div></div>
    <Err e={error || err} />
    <div className="grid g2">
      {stages.slice(1).map((s) => <div key={s} className="card" style={{ padding: 10 }}>
        <b>{NAMES[s]}</b><div className="muted" style={{ fontSize: 12 }}>{data?.bars?.[s]}</div></div>)}
    </div>
    {stages.map((s) => {
      const cs = (data?.candidates ?? []).filter((c: Json) => c.stage === s);
      if (!cs.length) return null;
      return <div key={s} className="card" style={{ marginTop: 12 }}>
        <h2>{NAMES[s]} <span className="muted" style={{ fontSize: 13 }}>· {cs.length}</span></h2>
        {cs.map((c: Json) => <div key={c.id} style={{ borderTop: "1px solid var(--border, #333)", padding: "8px 0" }}>
          <b>{c.title}</b>
          <div className="muted mono" style={{ fontSize: 12 }}>{c.rule_file}{c.timing ? ` · entry ${c.timing}` : ""} · stop ${c.exit.stop_usd} / target ${c.exit.target_usd} / {c.exit.time_bars} bars</div>
          <ul style={{ fontSize: 13, margin: "4px 0" }}>{(c.evidence ?? []).map((e: string, i: number) => <li key={i}>{e}</li>)}</ul>
          {c.expect && <div className="muted" style={{ fontSize: 12 }}>Backtest expectation: {c.expect.avg} $/trade (spread {c.expect.sd}, {c.expect.n} trades, {c.expect.from})</div>}
          {c.paper && <div className="notice">Paper: {c.paper.counted} counted · {c.paper.open} open · {c.paper.late_not_counted} logged late (not counted)
            {c.paper.avg != null && <> · {c.paper.avg} $/trade, win {Math.round(100 * c.paper.win)}%, PF {c.paper.pf}</>}
            {c.paper.expected_band && <> · expected band {c.paper.expected_band[0]} … {c.paper.expected_band[1]}</>}
            {c.paper.drift && <b> · DRIFT: live results are outside the backtest band</b>}</div>}
        </div>)}
      </div>;
    })}
    <div className="card" style={{ marginTop: 12 }}>
      <h2>Paper scorecard</h2>
      <div className="muted" style={{ fontSize: 12.5 }}>Pulls recent gold bars (Yahoo GC=F, read-only), logs each new signal of every candidate at the paper stage
        with the time it was logged and its planned exit, then settles finished ones. A signal first seen more than 30 minutes late is logged but never counted.</div>
      <div className="filters"><button className="primary" disabled={busy} onClick={scan}>{busy ? "Scanning…" : "Scan now"}</button></div>
      {msg && <div className="muted mono" style={{ fontSize: 12 }}>{msg}</div>}
    </div>
  </>;
}
