import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api";
import { Badge, Conf, Dir, Err, Ts, useApi } from "../components/ui";
import { EventDrawer } from "./Events";

export default function Review() {
  const { data, error, reload } = useApi("/api/review/queue?max_confidence=0.85");
  const { data: hist } = useApi<any[]>("/api/reviews");
  const [ev, setEv] = useState<string | null>(null);
  const [reviewer, setReviewer] = useState(localStorage.getItem("reviewer") ?? "");
  const [msg, setMsg] = useState<string | null>(null);
  async function act(entity_type: string, entity_id: string, action: string, extra: object = {}) {
    if (!reviewer) { setMsg("Enter reviewer name"); return; }
    localStorage.setItem("reviewer", reviewer);
    try { await api.post("/api/reviews", { entity_type, entity_id, action, reviewer, ...extra }); setMsg(`${action} saved`); reload(); }
    catch (e: any) { setMsg(e.message); }
  }
  return (
    <>
      <div className="page-head"><div><h1>Human Review</h1>
        <div className="muted">Lowest-confidence AI output first. Corrections never overwrite the original; they become labelled data (<a href="/api/reviews/export">export</a>).</div></div>
        <div className="filters"><input placeholder="reviewer name" value={reviewer} onChange={(e) => setReviewer(e.target.value)} />{msg && <span className="muted">{msg}</span>}</div></div>
      <Err e={error} />
      <div className="card table-wrap"><h2>Events to review ({data?.events?.length ?? 0})</h2>
        <table><thead><tr><th></th><th>Type</th><th>Dir</th><th>Conf</th><th>Speaker said</th><th>Actions</th></tr></thead>
          <tbody>{(data?.events ?? []).map((e: any) => <tr key={e.id}><td><Ts videoId={e.video_id} t={e.timestamp_sec} /></td><td>{e.type}</td><td><Dir d={e.direction} /></td>
            <td><Conf v={e.confidence} /></td><td className="muted">“{e.speaker_claim?.quote?.slice(0, 100)}”</td>
            <td style={{ whiteSpace: "nowrap" }}><button onClick={() => act("event", e.id, "verify")}>✓</button> <button onClick={() => act("event", e.id, "reject")}>✕</button> <button onClick={() => setEv(e.id)}>Inspect / correct</button></td></tr>)}</tbody></table></div>
      <div className="card"><h2>Rules (claims) to review</h2>
        {(data?.claims ?? []).map((c: any) => <div key={c.id} style={{ marginBottom: 10 }}>
          <Ts videoId={c.video_id} t={c.start_sec} /> <Conf v={c.confidence} /> <span className="quote">“{c.quote}”</span>
          <div style={{ marginTop: 4 }}><button onClick={() => act("claim", c.id, "verify")}>✓ Rule correctly extracted</button> <button onClick={() => act("claim", c.id, "reject")}>✕ Not a rule</button></div></div>)}
      </div>
      <div className="card"><h2>Videos missing symbol</h2>
        {(data?.videos_missing_symbol ?? []).map((v: any) => <div key={v.id} className="filters">
          <Link to={`/videos/${v.id}`}>{v.title}</Link> <span className="muted">inferred: {v.inferred?.symbol ?? "?"} / {v.inferred?.timeframe ?? "?"}</span>
          <button onClick={() => act("video", v.id, "correct", { field: "symbol", corrected: v.inferred?.symbol })} disabled={!v.inferred?.symbol}>Confirm symbol</button>
          <button onClick={() => act("video", v.id, "correct", { field: "timeframe", corrected: v.inferred?.timeframe })} disabled={!v.inferred?.timeframe}>Confirm timeframe</button></div>)}
      </div>
      <div className="card table-wrap"><h2>Review history</h2>
        <table><thead><tr><th>When</th><th>Reviewer</th><th>Entity</th><th>Action</th><th>Original → corrected</th></tr></thead>
          <tbody>{(hist ?? []).map((r) => <tr key={r.id}><td className="mono">{r.created_at.slice(0, 19)}</td><td>{r.reviewer}</td><td>{r.entity_type} <span className="mono muted">{r.entity_id}</span></td>
            <td><Badge s={r.action.toUpperCase()} /></td><td className="mono">{r.field ? `${r.field}: ${JSON.stringify(r.original)} → ${JSON.stringify(r.corrected)}` : ""}</td></tr>)}</tbody></table></div>
      {ev && <EventDrawer id={ev} onClose={() => { setEv(null); reload(); }} />}
    </>
  );
}
