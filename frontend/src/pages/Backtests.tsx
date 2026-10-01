import { Link } from "react-router-dom";
import { fmtNum, fmtPct } from "../api";
import { Badge, Err, useApi } from "../components/ui";

export default function Backtests() {
  const { data, error } = useApi<any[]>("/api/backtests");
  return (
    <>
      <div className="page-head"><div><h1>Backtests (experiments)</h1>
        <div className="muted">Every experiment is kept — the count feeds multiple-testing correction. Verdicts are machine suggestions; humans decide hypothesis status.</div></div></div>
      <Err e={error} />
      <div className="card table-wrap"><table>
        <thead><tr><th>Experiment</th><th>Dataset</th><th>Verdict</th><th className="num">Anchors</th><th className="num">Trades</th><th className="num">Target-first</th><th className="num">Expectancy</th><th>Spec</th></tr></thead>
        <tbody>{(data ?? []).map((b) => <tr key={b.id}>
          <td><Link to={`/backtests/${b.id}`}>{b.id}</Link><div className="muted">{b.created_at?.slice(0, 16).replace("T", " ")}</div>
            {b.hypothesis_id && <Link to={`/hypotheses/${b.hypothesis_id}`} className="muted">hypothesis</Link>}</td>
          <td>{b.dataset?.symbol} {b.dataset?.timeframe}<div className="muted">{b.dataset?.bars} bars</div></td>
          <td><Badge s={b.verdict} /></td><td className="num">{b.summary?.anchors}</td><td className="num">{b.summary?.qualified}</td>
          <td className="num">{fmtPct(b.summary?.target_first_rate)}</td><td className="num">{fmtNum(b.summary?.expectancy_r)}R</td>
          <td className="mono muted" style={{ fontSize: 11.5, maxWidth: 420 }}>{b.spec_description}</td></tr>)}</tbody>
      </table></div>
    </>
  );
}
