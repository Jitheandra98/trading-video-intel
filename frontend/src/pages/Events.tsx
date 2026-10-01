import { useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api } from "../api";
import { Badge, Conf, Dir, Err, Json, Ts, useApi } from "../components/ui";

export function EventDrawer({ id, onClose }: { id: string; onClose: () => void }) {
  const { data, reload } = useApi(`/api/events/${id}`);
  const [reviewer, setReviewer] = useState(localStorage.getItem("reviewer") ?? "");
  const [field, setField] = useState("direction");
  const [val, setVal] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  async function review(action: string) {
    if (!reviewer) { setMsg("Enter your reviewer name"); return; }
    localStorage.setItem("reviewer", reviewer);
    try {
      await api.post("/api/reviews", { entity_type: "event", entity_id: id, action, reviewer, field: action === "correct" ? field : undefined,
        corrected: action === "correct" ? (val === "" ? null : val) : undefined });
      setMsg(`Saved (${action}). Original AI output preserved.`); reload();
    } catch (e: any) { setMsg(e.message); }
  }
  if (!data) return <div className="drawer">Loading…</div>;
  const e = data.event, o = data.original;
  return (
    <div className="drawer">
      <div style={{ display: "flex", justifyContent: "space-between" }}><h2>{e.type} <Dir d={e.direction} /></h2><button onClick={onClose}>Close</button></div>
      <div className="kv">
        <div>video</div><div><Ts videoId={e.video_id} t={e.timestamp_sec} /> <span className="mono muted">{e.video_id}</span></div>
        <div>extraction score</div><div><Conf v={e.confidence} /> <span className="muted" style={{ fontSize: 11 }}>heuristic, uncalibrated: did the trader refer to this event? (not: did it happen)</span></div>
        <div>breakdown</div><div className="mono" style={{ fontSize: 11 }}>transcription {String(e.confidence_breakdown?.transcription)} · term {e.confidence_breakdown?.term_match} · frame support {e.confidence_breakdown?.frame_support ?? e.confidence_breakdown?.vision}</div>
        <div>context</div><div>{e.symbol ?? "?"} · {e.timeframe ?? "?"} · session {e.session ?? "?"}</div>
        <div>review</div><div><Badge s={o.review_status} /></div>
        <div>extractor</div><div className="mono">{e.extractor} · ontology {e.ontology_version}</div>
      </div>
      <h3 style={{ marginTop: 14 }}>A · Speaker claim (what the trader said)</h3>
      <div className="quote">“{e.speaker_claim?.quote}”</div>
      <h3>B · On-screen evidence (what the trader drew + any AI reading of the chart)</h3>
      <div className="muted" style={{ fontSize: 12 }}>Annotations show what the trader marked, not what price did. Market facts need OHLCV reconstruction.</div>
      {data.evidence.frames.map((f: any) => <img key={f.id} src={`/api/frames/${f.id}/image`} style={{ width: "100%", borderRadius: 6 }} />)}
      <Json v={e.visual_observation} />
      {(e.confidence_breakdown?.notes ?? []).map((n: string) => <div key={n} className="notice">{n}</div>)}
      <h3>Evidence links</h3>
      <div className="kv">{Object.entries(data.evidence).map(([k, v]: any) => <><div key={k}>{k}</div><div>{v.length}{k === "segments" && v.map((s: any) => <div key={s.id} className="muted">“{s.text}”</div>)}
        {k === "ocr" && v.map((x: any) => <div key={x.id} className="mono">{x.text} ({x.confidence})</div>)}</div></>)}</div>
      {data.parent && <p>Parent event: {data.parent.type} @ {data.parent.timestamp_sec?.toFixed(1)}s</p>}
      <h3 style={{ marginTop: 14 }}>Human review</h3>
      <div className="filters">
        <input placeholder="reviewer" value={reviewer} onChange={(x) => setReviewer(x.target.value)} size={12} />
        <button onClick={() => review("verify")}>✓ Verify</button>
        <button onClick={() => review("reject")}>✕ Reject</button>
      </div>
      <div className="filters">
        <select value={field} onChange={(x) => setField(x.target.value)}>{["type", "direction", "symbol", "timeframe", "session"].map((f) => <option key={f}>{f}</option>)}</select>
        <input placeholder="corrected value" value={val} onChange={(x) => setVal(x.target.value)} />
        <button onClick={() => review("correct")}>Save correction</button>
      </div>
      {msg && <div className="muted">{msg}</div>}
      {data.reviews.map((r: any) => <div key={r.id} className="muted mono" style={{ fontSize: 12 }}>{r.created_at.slice(0, 19)} {r.reviewer}: {r.action} {r.field ?? ""} {r.field ? `${JSON.stringify(r.original)} → ${JSON.stringify(r.corrected)}` : ""}</div>)}
    </div>
  );
}

export default function Events() {
  const [sp, setSp] = useSearchParams();
  const f = (k: string) => sp.get(k) ?? "";
  const qs = new URLSearchParams();
  ["type", "direction", "symbol", "timeframe", "session", "video_id", "review_status"].forEach((k) => f(k) && qs.set(k, f(k)));
  qs.set("min_confidence", f("min_confidence") || "0");
  const { data, error } = useApi<any[]>(`/api/events?${qs}`);
  const { data: onto } = useApi("/api/ontology");
  const types = useMemo(() => Object.keys(onto?.event_types ?? {}).concat(onto?.sequence_core_types ?? []).filter((v, i, a) => a.indexOf(v) === i).sort(), [onto]);
  const set = (k: string, v: string) => { const n = new URLSearchParams(sp); v ? n.set(k, v) : n.delete(k); n.delete("id"); setSp(n); };
  const open = sp.get("id");
  return (
    <>
      <div className="page-head"><div><h1>Event Explorer</h1><div className="muted">Video-derived events. Each keeps the speaker claim and the visual observation separate.</div></div></div>
      <Err e={error} />
      <div className="filters card">
        <label>Type<select value={f("type")} onChange={(e) => set("type", e.target.value)}><option value="">any</option>{types.map((t) => <option key={t}>{t}</option>)}</select></label>
        <label>Direction<select value={f("direction")} onChange={(e) => set("direction", e.target.value)}><option value="">any</option>{["BULLISH", "BEARISH", "SELL_SIDE", "BUY_SIDE"].map((t) => <option key={t}>{t}</option>)}</select></label>
        <label>Session<select value={f("session")} onChange={(e) => set("session", e.target.value)}><option value="">any</option>{["asia", "london", "ny_am", "ny_pm"].map((t) => <option key={t}>{t}</option>)}</select></label>
        <label>Symbol<input value={f("symbol")} onChange={(e) => set("symbol", e.target.value.toUpperCase())} size={8} /></label>
        <label>Timeframe<input value={f("timeframe")} onChange={(e) => set("timeframe", e.target.value)} size={5} /></label>
        <label>Min confidence<input type="number" step="0.05" min="0" max="1" value={f("min_confidence") || "0"} onChange={(e) => set("min_confidence", e.target.value)} style={{ width: 70 }} /></label>
        <label>Review<select value={f("review_status")} onChange={(e) => set("review_status", e.target.value)}><option value="">any</option>{["AI_GENERATED", "HUMAN_VERIFIED", "HUMAN_CORRECTED", "HUMAN_REJECTED"].map((t) => <option key={t}>{t}</option>)}</select></label>
        <span className="muted">{data?.length ?? 0} events</span>
      </div>
      <div className="card table-wrap">
        <table><thead><tr><th>Evidence</th><th>Video</th><th>Type</th><th>Direction</th><th>Symbol / TF</th><th>Session</th><th title="Heuristic extraction score, uncalibrated">Score</th><th>Sources</th><th>Review</th><th>Speaker said</th></tr></thead>
          <tbody>{(data ?? []).map((e) => (
            <tr key={e.id} className={`clickable ${open === e.id ? "selected" : ""}`} onClick={() => { const n = new URLSearchParams(sp); n.set("id", e.id); setSp(n); }}>
              <td onClick={(x) => x.stopPropagation()}><Ts videoId={e.video_id} t={e.timestamp_sec} /></td>
              <td><Link to={`/videos/${e.video_id}`} onClick={(x) => x.stopPropagation()}>{(e.video_title ?? "").slice(0, 28)}</Link></td>
              <td>{e.type}</td><td><Dir d={e.direction} /></td><td>{e.symbol ?? "—"} / {e.timeframe ?? "—"}</td><td>{e.session ?? "—"}</td>
              <td><Conf v={e.confidence} /></td><td className="muted">{(e.sources ?? []).join("+")}</td><td><Badge s={e.review_status} /></td>
              <td className="muted" style={{ maxWidth: 320 }}>“{(e.speaker_claim?.quote ?? "").slice(0, 90)}”</td>
            </tr>))}</tbody></table>
      </div>
      {open && <EventDrawer id={open} onClose={() => { const n = new URLSearchParams(sp); n.delete("id"); setSp(n); }} />}
    </>
  );
}
