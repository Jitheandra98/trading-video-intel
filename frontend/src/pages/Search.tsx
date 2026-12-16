import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Badge, Conf, Dir, Err, Ts, useApi } from "../components/ui";

const EXAMPLES = ["show me every video where the trader discusses liquidity sweeps", "show all bullish FVG setups after sell-side sweeps",
  "find sequences containing sweep → displacement → FVG", "show hypotheses about London session"];

export default function Search() {
  const [sp, setSp] = useSearchParams();
  const q = sp.get("q") ?? "";
  const [text, setText] = useState(q);
  const { data, error, loading } = useApi(q ? `/api/search?q=${encodeURIComponent(q)}` : null);
  const rag = useApi(q ? `/api/rag/search?q=${encodeURIComponent(q)}&k=12` : null);
  return (
    <>
      <div className="page-head"><div><h1>Search</h1><div className="muted">Meaning search (local embeddings + keywords + reranker, nothing leaves this Mac) plus ontology-structured search.</div></div></div>
      <form className="filters card" onSubmit={(e) => { e.preventDefault(); setSp({ q: text }); }}>
        <input value={text} onChange={(e) => setText(e.target.value)} style={{ flex: 1, minWidth: 260 }} placeholder="e.g. sweep -> displacement -> FVG" />
        <button className="primary">Search</button>
        <div style={{ width: "100%" }} className="muted">Try: {EXAMPLES.map((x) => <a key={x} href="#" onClick={(e) => { e.preventDefault(); setText(x); setSp({ q: x }); }} style={{ marginRight: 12 }}>{x}</a>)}</div>
      </form>
      <Err e={error} />
      {loading && <div className="muted">Searching…</div>}
      {rag.data && <div className="card"><h2>Best passages by meaning</h2>
        {!rag.data.ready && <div className="muted">{rag.data.note}</div>}
        {rag.data.ready && <div className="muted" style={{ marginBottom: 6 }}>{rag.data.meta.chunks} passages indexed · {rag.data.meta.embed_model} + BM25 + {rag.data.meta.rerank_model}</div>}
        {(rag.data.results || []).map((r: any, i: number) => <div key={i} style={{ marginBottom: 8 }}>
          <div><Link to={`/videos/${r.source_id}`}>{r.title || r.source_id}</Link> {r.time != null && r.t != null ? <Ts videoId={r.source_id} t={r.t} /> : null} <Badge s={r.type} /> <span className="muted">{r.creator}</span></div>
          <div className="secondary" style={{ fontSize: 13 }}>{r.text.length > 420 ? r.text.slice(0, 420) + "…" : r.text}</div></div>)}
      </div>}
      {data && <>
        <div className="card"><h3>Interpreted as</h3><div className="mono" style={{ fontSize: 12 }}>concepts: {data.parsed.concepts.map((c: any) => `${c.concept}${c.direction ? `(${c.direction})` : ""}`).join(", ") || "—"}
          {data.parsed.ordered_types.length ? ` · ordered: ${data.parsed.ordered_types.join(" → ")}` : ""} · sessions: {data.parsed.sessions.join(", ") || "—"}</div></div>
        <div className="grid g2">
          <div className="card"><h2>Videos ({data.videos.length})</h2>{data.videos.map((v: any) => <div key={v.id}><Link to={`/videos/${v.id}`}>{v.title}</Link> <span className="muted">{v.hits} hits</span></div>)}
            <h2 style={{ marginTop: 12 }}>Sequences ({data.sequences.length})</h2>{data.sequences.map((s: any) => <div key={s.id} className="mono" style={{ fontSize: 12 }}><Ts videoId={s.video_id} t={s.start_sec} /> {s.signature.replaceAll(">", " → ")}</div>)}
            <h2 style={{ marginTop: 12 }}>Hypotheses ({data.hypotheses.length})</h2>{data.hypotheses.map((h: any) => <div key={h.id}><Link to={`/hypotheses/${h.id}`}>{h.title}</Link> <Badge s={h.status} /></div>)}</div>
          <div className="card"><h2>Events ({data.events.length})</h2>
            <table><tbody>{data.events.map((e: any) => <tr key={e.id}><td><Ts videoId={e.video_id} t={e.t} /></td><td>{e.type}</td><td><Dir d={e.direction} /></td><td><Conf v={e.confidence} /></td></tr>)}</tbody></table>
            <h2 style={{ marginTop: 12 }}>Transcript passages</h2>{data.segments.map((s: any) => <div key={s.id} style={{ marginBottom: 4 }}><Ts videoId={s.video_id} t={s.t} /> <span className="secondary">{s.text}</span> <span className="muted">({s.score})</span></div>)}
            <h2 style={{ marginTop: 12 }}>Rules</h2>{data.claims.map((c: any) => <div key={c.id}><Ts videoId={c.video_id} t={c.t} /> <span className="quote">“{c.quote}”</span></div>)}</div>
        </div></>}
    </>
  );
}
