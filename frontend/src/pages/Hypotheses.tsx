import { useState } from "react";
import { Link } from "react-router-dom";
import { api, fmtNum } from "../api";
import { Badge, Conf, Err, useApi } from "../components/ui";

export default function Hypotheses() {
  const [status, setStatus] = useState("");
  const { data, error, reload } = useApi<any[]>(`/api/hypotheses${status ? `?status=${status}` : ""}`);
  return (
    <>
      <div className="page-head"><div><h1>Hypotheses</h1>
        <div className="muted">Generated from video rules and narrated sequences. Confidence = faithfulness to the sources, NOT probability of profit. Only a human can mark SUPPORTED.</div></div>
        <div className="filters"><select value={status} onChange={(e) => setStatus(e.target.value)}><option value="">all statuses</option>
          {["DISCOVERED", "READY_FOR_TEST", "TESTING", "INCONCLUSIVE", "SUPPORTED", "REJECTED", "FORWARD_TEST"].map((s) => <option key={s}>{s}</option>)}</select>
          <button onClick={() => api.post("/api/hypotheses/regenerate", {}).then(reload)}>Regenerate</button></div></div>
      <Err e={error} />
      <div className="card table-wrap">
        <table><thead><tr><th>Hypothesis</th><th>Status</th><th className="num">Video sources</th><th>Faithfulness</th><th>Not operationalized</th><th>Latest test</th></tr></thead>
          <tbody>{(data ?? []).map((h) => {
            const bt = h.backtests?.[h.backtests.length - 1];
            return <tr key={h.id}><td><Link to={`/hypotheses/${h.id}`}>{h.title}</Link><div className="muted" style={{ fontSize: 12 }}>{h.statement.slice(0, 160)}…</div></td>
              <td><Badge s={h.status} /></td><td className="num">{h.video_sample_count}</td><td><Conf v={h.confidence} /></td>
              <td className="muted">{(h.unoperationalized ?? []).join(", ") || "—"}</td>
              <td>{bt ? <><Badge s={bt.verdict} /> <span className="muted">n={bt.qualified} E={fmtNum(bt.expectancy_r)}R</span></> : <span className="muted">untested</span>}</td></tr>;
          })}</tbody></table>
      </div>
    </>
  );
}
