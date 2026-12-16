import { Link } from "react-router-dom";
import { Badge, Err, Tile, useApi } from "../components/ui";

export default function Dashboard() {
  const { data: s, error } = useApi("/api/stats");
  const { data: h } = useApi("/api/health");
  const { data: hyps } = useApi<any[]>("/api/hypotheses");
  const { data: bts } = useApi<any[]>("/api/backtests");
  return (
    <>
      <div className="page-head"><div><h1>Dashboard</h1>
        <div className="muted">Video claims are hypotheses, not facts. Only independent OHLCV tests produce statistics.</div></div></div>
      <Err e={error} />
      {s && <div className="tiles">
        <Tile label="videos processed" value={`${s.videos_processed}/${s.videos}`} />
        <Tile label="events extracted" value={s.events} />
        <Tile label="event sequences" value={s.sequences} />
        <Tile label="rules / claims" value={s.claims} />
        <Tile label="hypotheses generated" value={s.hypotheses} />
        <Tile label="ready for test" value={s.hypotheses_ready} />
        <Tile label="rules tested (Lab)" value={s.lab_rules_tested} hint="every rule run in the Strategy Lab, batches included" />
        <Tile label="Lab trials" value={s.lab_trials} hint="every variant tried counts toward the luck checks" />
        <Tile label={`older backtests (${s.hypotheses_tested} hypotheses)`} value={s.backtests} />
        <Tile label="est. API cost" value={`$${s.est_api_cost_usd.toFixed(2)}`} />
      </div>}
      <div className="grid g2">
        <div className="card"><h2>Events by type</h2>
          {s && <table><tbody>{Object.entries(s.events_by_type as Record<string, number>).sort((a, b) => b[1] - a[1]).map(([k, v]) =>
            <tr key={k}><td><Link to={`/events?type=${k}`}>{k}</Link></td><td className="num">{v}</td></tr>)}</tbody></table>}
        </div>
        <div className="card"><h2>Hypotheses</h2>
          <table><thead><tr><th>Hypothesis</th><th>Status</th><th className="num">Videos</th></tr></thead>
            <tbody>{(hyps ?? []).slice(0, 10).map((x) => <tr key={x.id}><td><Link to={`/hypotheses/${x.id}`}>{x.title}</Link></td>
              <td><Badge s={x.status} /></td><td className="num">{x.video_sample_count}</td></tr>)}</tbody></table>
        </div>
      </div>
      <div className="grid g2">
        <div className="card"><h2>Recent experiments</h2>
          <table><thead><tr><th>Spec</th><th>Verdict (machine)</th><th className="num">Trades</th></tr></thead>
            <tbody>{(bts ?? []).slice(0, 8).map((b) => <tr key={b.id}><td><Link to={`/backtests/${b.id}`} className="mono">{(b.spec_description ?? "").slice(0, 90)}…</Link></td>
              <td><Badge s={b.verdict} /></td><td className="num">{b.summary?.qualified}</td></tr>)}</tbody></table>
        </div>
        <div className="card"><h2>Providers</h2>
          {h && <div className="kv">{Object.entries(h.providers).map(([k, v]) => <><div key={k}>{k}</div><div className="mono">{String(v)}</div></>)}</div>}
        </div>
      </div>
    </>
  );
}
