import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api } from "../api";
import { Badge, Conf, Dir, Err, Json, Ts, useApi } from "../components/ui";
import { RandomExitsPanel } from "./RandomExits";

export default function HypothesisDetail() {
  const { id } = useParams();
  const nav = useNavigate();
  const { data, error, reload } = useApi(`/api/hypotheses/${id}`);
  const { data: ds } = useApi<any[]>("/api/datasets");
  const { data: graph } = useApi(`/api/graph/hypothesis/${id}`);
  const [dataset, setDataset] = useState("");
  const [running, setRunning] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [reviewer, setReviewer] = useState(localStorage.getItem("reviewer") ?? "");
  const [newStatus, setNewStatus] = useState("");
  const [note, setNote] = useState("");

  async function runTest() {
    setRunning(true); setMsg(null);
    try { const r = await api.post(`/api/hypotheses/${id}/test`, { dataset_id: dataset || ds?.[0]?.id }); nav(`/backtests/${r.backtest_id}`); }
    catch (e: any) { setMsg(e.message); } finally { setRunning(false); }
  }
  async function setStatus() {
    if (!reviewer) { setMsg("reviewer name required"); return; }
    if (!newStatus) { setMsg("choose a status"); return; }
    if (["SUPPORTED", "FORWARD_TEST"].includes(newStatus)) {
      const latest = data?.forward?.[0]?.verdict ?? "no test yet";
      if (!window.confirm(`Mark this hypothesis ${newStatus}? Its latest test verdict is: ${latest}. This is your judgement, recorded with your name.`)) return;
    }
    localStorage.setItem("reviewer", reviewer);
    try { await api.post("/api/reviews", { entity_type: "hypothesis", entity_id: id, action: "set_status", corrected: newStatus, reviewer, note }); reload(); setMsg("Status updated (logged in review history)."); }
    catch (e: any) { setMsg(e.message); }
  }
  if (error) return <Err e={error} />;
  if (!data) return <div className="muted">Loading…</div>;
  const h = data.hypothesis;
  return (
    <>
      <div className="page-head"><div><h1>{h.title}</h1><div className="muted mono">{h.id} · generator {h.generator}</div></div><Badge s={h.status} /></div>
      <div className="grid g2">
        <div className="card">
          <h2>Statement</h2><p>{h.statement}</p>
          <div className="kv">
            <div>source-fidelity score</div><div><Conf v={h.confidence} title="Heuristic: how well the hypothesis reflects its sources. Not a probability of profit." /></div>
            <div>video sample count</div><div>{h.video_sample_count} <span className="muted">(how often expressed — not evidence)</span></div>
            <div>not operationalized</div><div>{(h.unoperationalized ?? []).join(", ") || "—"}</div>
            <div>notes</div><div className="muted">{h.notes ?? "—"}</div>
          </div>
          <h3 style={{ marginTop: 12 }}>Conditions (ontology level)</h3>
          <table><tbody>{h.conditions.map((c: any, i: number) => <tr key={i}><td className="muted">{c.slot}</td><td>{c.negated ? "NOT " : ""}{c.concept}</td><td><Dir d={c.direction} /></td></tr>)}</tbody></table>
          <h3 style={{ marginTop: 12 }}>Expected outcome</h3><p>{h.outcome.description}</p>
        </div>
        <div className="card">
          <h2>Operational test spec <Badge s={h.operationalization === "faithful" ? "FAITHFUL" : "BLOCKED"} /></h2>
          {h.operationalization === "faithful" && h.test_spec ? <Json v={h.test_spec} />
            : <div className="notice">No faithful test: {(h.unoperationalized ?? []).join(", ") || "rule incomplete"} cannot be expressed deterministically yet. Unsupported concepts block the rule instead of being silently replaced.</div>}
          {(h.assumptions ?? []).length > 0 && <><h3 style={{ marginTop: 10 }}>Assumptions (not stated by the source)</h3>
            <ul>{h.assumptions.map((a: string) => <li key={a} className="muted">{a}</li>)}</ul></>}
          {h.approx_spec && <><h3 style={{ marginTop: 10 }}>Approximate variant (separately named — NOT the source rule)</h3>
            <ul>{(h.approximations ?? []).map((a: string) => <li key={a} className="muted">{a}</li>)}</ul>
            <Json v={h.approx_spec} /></>}
          <h3 style={{ marginTop: 12 }}>Run historical test</h3>
          <div className="filters">
            <Link className="btn primary" to={`/lab?hypothesis=${h.id}`} style={{ color: "#fff", background: "var(--accent)", borderColor: "var(--accent)" }}>Open in Strategy Lab ($ stops &amp; targets) →</Link>
          </div>
          {h.test_spec && <div className="filters">
            <select value={dataset} onChange={(e) => setDataset(e.target.value)}>{(ds ?? []).map((d) => <option key={d.id} value={d.id}>{d.symbol} {d.timeframe} · {d.rows} bars · {d.source}</option>)}</select>
            <button disabled={running || !ds?.length} onClick={runTest}>{running ? "Running…" : "Classic R test"}</button>
          </div>}
          {!ds?.length && <div className="muted">Load OHLCV on the Market Data page first.</div>}
          <h3 style={{ marginTop: 12 }}>Human decision</h3>
          <div className="filters">
            <input placeholder="reviewer" value={reviewer} onChange={(e) => setReviewer(e.target.value)} size={10} />
            <select value={newStatus} onChange={(e) => setNewStatus(e.target.value)}><option value="">— status —</option>{["SUPPORTED", "REJECTED", "INCONCLUSIVE", "FORWARD_TEST", "READY_FOR_TEST", "DISCOVERED"].map((s) => <option key={s}>{s}</option>)}</select>
            <input placeholder="rationale" value={note} onChange={(e) => setNote(e.target.value)} />
            <button onClick={setStatus}>Set status</button>
          </div>
          {msg && <div className="muted">{msg}</div>}
          {data.reviews.map((r: any) => <div key={r.id} className="muted mono" style={{ fontSize: 12 }}>{r.created_at.slice(0, 19)} {r.reviewer}: {JSON.stringify(r.original)} → {JSON.stringify(r.corrected)} {r.note ?? ""}</div>)}
        </div>
      </div>

      <RandomExitsPanel hypothesisId={h.id} datasets={ds ?? []} />

      <div className="card">
        <h2>Provenance ← backward (hypothesis → sources → events → timestamps → frames → transcript)</h2>
        {data.backward.map((b: any, i: number) => (
          <div className="tree-node" key={i}>
            <b>{b.type === "claim" ? "Rule stated in video" : "Narrated event sequence"}</b> · <Link to={`/videos/${b.video.id}`}>{b.video.title}</Link>
            <div className="tree">
              {b.type === "claim" && <>
                <div><Ts videoId={b.video.id} t={b.claim.start_sec} /> <Conf v={b.claim.confidence} /> <span className="muted">{b.claim.extractor}</span></div>
                <div className="quote">“{b.claim.quote}”</div>
                {b.evidence.segments.map((s: any) => <div key={s.id} className="muted" style={{ fontSize: 12 }}>segment <Ts videoId={b.video.id} t={s.start_sec} /> “{s.text}” (ASR conf {s.confidence?.toFixed(2)})</div>)}
              </>}
              {b.type === "sequence" && <>
                <div className="mono" style={{ fontSize: 12 }}>{b.sequence.signature.replaceAll(">", " → ")}</div>
                {b.events.map((e: any) => (
                  <div className="tree-node" key={e.event.id}><Ts videoId={b.video.id} t={e.event.timestamp_sec} /> <b>{e.event.type}</b> <Dir d={e.event.direction} /> <Conf v={e.event.confidence} />
                    <div className="tree">
                      <div className="quote">“{e.event.speaker_claim?.quote}”</div>
                      {e.evidence.frames.map((f: any) => <div key={f.id} style={{ display: "flex", gap: 8, alignItems: "center" }}>
                        <img src={`/api/frames/${f.id}/image`} style={{ width: 150, borderRadius: 5 }} />
                        <span className="muted" style={{ fontSize: 12 }}>frame @ {f.timestamp_sec.toFixed(1)}s · visual weight {f.weight}{e.event.visual_observation?.ocr_label_match ? ` · OCR label: ${e.event.visual_observation.ocr_label_match.join(", ")}` : ""}</span></div>)}
                    </div></div>))}
              </>}
            </div>
          </div>
        ))}
      </div>
      <div className="card">
        <h2>Provenance → forward (historical tests → occurrences → statistics)</h2>
        {data.forward.length ? <table><thead><tr><th>Experiment</th><th>Dataset</th><th>Machine verdict</th><th className="num">Trades</th><th className="num">Target-first</th><th className="num">Expectancy</th></tr></thead>
          <tbody>{data.forward.map((b: any) => <tr key={b.id}><td><Link to={`/backtests/${b.id}`}>{b.id}</Link></td><td className="mono">{b.dataset_id}</td>
            <td><Badge s={b.verdict} /></td><td className="num">{b.summary.qualified}</td><td className="num">{b.summary.target_first_rate ?? "—"}</td>
            <td className="num">{b.summary.expectancy_r ?? "—"}R</td></tr>)}</tbody></table> : <div className="muted">Not tested yet.</div>}
      </div>
      {graph && <div className="card"><h2>Knowledge graph neighbourhood</h2>
        <div className="muted" style={{ fontSize: 12, marginBottom: 6 }}>{graph.nodes.length} nodes · {graph.edges.length} edges</div>
        <div className="table-wrap"><table><thead><tr><th>Source</th><th>Edge</th><th>Target</th></tr></thead>
          <tbody>{graph.edges.slice(0, 60).map((e: any, i: number) => {
            const lab = (n: string) => graph.nodes.find((x: any) => x.id === n);
            const a = lab(e.source), b = lab(e.target);
            return <tr key={i}><td><span className="badge">{a?.kind}</span> {String(a?.label ?? e.source).slice(0, 50)}</td><td className="mono">{e.type}</td>
              <td><span className="badge">{b?.kind}</span> {String(b?.label ?? e.target).slice(0, 50)}</td></tr>;
          })}</tbody></table></div></div>}
    </>
  );
}
