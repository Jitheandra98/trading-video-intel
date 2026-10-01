import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { api, fmtTs } from "../api";
import { Timeline } from "../components/charts";
import { Badge, Conf, Dir, Err, Json, Ts, useApi } from "../components/ui";

function highlight(text: string, mentions: any[]) {
  if (!mentions?.length) return text;
  const parts: React.ReactNode[] = [];
  let rest = text, key = 0;
  for (const m of mentions) {
    const i = rest.toLowerCase().indexOf(String(m.surface).toLowerCase());
    if (i < 0) continue;
    parts.push(rest.slice(0, i));
    parts.push(<span key={key++} className="mention" title={`${m.concept}${m.direction ? " · " + m.direction : ""} · ${m.match_kind} ${m.confidence}${m.negated ? " · NEGATED" : ""}${m.hypothetical ? " · rule-talk" : ""}`}>{rest.slice(i, i + m.surface.length)}</span>);
    rest = rest.slice(i + m.surface.length);
  }
  parts.push(rest);
  return parts;
}

export default function VideoDetail() {
  const { id } = useParams();
  const [sp] = useSearchParams();
  const vref = useRef<HTMLVideoElement>(null);
  const [now, setNow] = useState(0);
  const [frameSel, setFrameSel] = useState<string | null>(null);
  const { data: v, error, reload } = useApi(`/api/videos/${id}`);
  const { data: tr } = useApi<any[]>(`/api/videos/${id}/transcript`);
  const { data: frames } = useApi<any[]>(`/api/videos/${id}/frames`);
  const { data: tl } = useApi(`/api/videos/${id}/timeline`);
  const { data: fdetail } = useApi(frameSel ? `/api/frames/${frameSel}` : null);
  const [ytStart, setYtStart] = useState<number | null>(null);
  const ytId: string | null = v && (v.meta?.media_deleted || v.meta?.media === "audio_only") && v.meta?.platform === "Youtube" ? v.meta.platform_id : null;
  const seek = (t: number) => {
    if (ytId) { setYtStart(t); setNow(t); return; }
    if (vref.current) { vref.current.currentTime = t; vref.current.play().catch(() => {}); } setNow(t);
  };

  useEffect(() => {
    const t = parseFloat(sp.get("t") ?? "");
    if (!isNaN(t) && vref.current) {
      const go = () => { vref.current!.currentTime = Math.max(0, t - 1.5); setNow(t); };
      if (vref.current.readyState >= 1) go(); else vref.current.addEventListener("loadedmetadata", go, { once: true });
    }
  }, [sp, v]);
  const activeSeg = useMemo(() => (tr ?? []).find((s) => now >= s.start_sec && now < s.end_sec + 0.3)?.id, [tr, now]);
  useEffect(() => { document.getElementById(`seg-${activeSeg}`)?.scrollIntoView({ block: "nearest" }); }, [activeSeg]);
  const nearestFrame = useMemo(() => {
    if (!frames?.length) return null;
    return frames.reduce((b, f) => (f.timestamp_sec <= now + 0.5 && f.timestamp_sec > (b?.timestamp_sec ?? -1) ? f : b), null as any);
  }, [frames, now]);

  if (error) return <Err e={error} />;
  if (!v) return <div className="muted">Loading…</div>;
  const items = [
    ...(tl?.events ?? []).map((e: any) => ({ t: e.timestamp_sec, label: `${e.type} ${e.direction ?? ""}`, dir: e.direction, kind: "event" as const, conf: e.confidence })),
    ...(tl?.claims ?? []).map((c: any) => ({ t: c.start_sec, label: `rule: ${c.quote.slice(0, 60)}…`, kind: "claim" as const, conf: c.confidence })),
    ...(frames ?? []).map((f: any) => ({ t: f.timestamp_sec, label: `frame · ${f.classification?.label ?? "?"}`, kind: "frame" as const })),
  ];
  return (
    <>
      <div className="page-head">
        <div><h1>{v.title || v.filename}</h1>
          <div className="muted">{v.id} · {fmtTs(v.duration_sec)} · {v.width}×{v.height} · {v.fps?.toFixed(1)} fps · symbol {v.symbol ?? `${v.meta?.inferred?.symbol ?? "?"} (inferred)`} · tf {v.timeframe ?? `${v.meta?.inferred?.timeframe ?? "?"} (inferred)`}</div></div>
        <div style={{ display: "flex", gap: 8, alignItems: "center" }}><Badge s={v.status} />
          <button onClick={() => api.post(`/api/videos/${id}/process`, {}).then(reload)}>Re-process</button></div>
      </div>
      <div className="video-layout">
        <div>
          {ytId ? <>
            <iframe key={ytStart ?? -1} title="source video" style={{ width: "100%", aspectRatio: "16/9", border: 0, borderRadius: 8 }}
              src={`https://www.youtube-nocookie.com/embed/${ytId}?start=${Math.floor(Math.max(0, (ytStart ?? parseFloat(sp.get("t") ?? "0")) - 1.5))}${ytStart != null ? "&autoplay=1" : ""}`}
              allow="autoplay; encrypted-media; picture-in-picture" allowFullScreen />
            <div className="muted" style={{ fontSize: 12 }}>Local copy deleted after processing — playing from YouTube. Click any timestamp to jump there.</div>
          </> : <video ref={vref} src={`/api/videos/${id}/media`} controls onTimeUpdate={(e) => setNow((e.target as HTMLVideoElement).currentTime)} />}
          <div className="card" style={{ marginTop: 10 }}>
            <Timeline duration={v.duration_sec ?? 1} items={items} current={now} onSeek={seek} />
          </div>
        </div>
        <div className="card transcript">
          <h2>Transcript <span className="muted" style={{ fontWeight: 400 }}>· highlighted = ontology concepts (hover)</span></h2>
          {(tr ?? []).map((s) => (
            <div key={s.id} id={`seg-${s.id}`} className={`seg ${s.id === activeSeg ? "active" : ""}`} onClick={() => seek(s.start_sec)}>
              <span className="ts">{fmtTs(s.start_sec)}</span>
              <span>{highlight(s.text, s.mentions)} {s.confidence != null && <span className="muted" style={{ fontSize: 11 }}>({s.confidence.toFixed(2)})</span>}</span>
            </div>
          ))}
          {tr && !tr.length && <div className="muted">No transcript (no audio, or transcription disabled).</div>}
        </div>
      </div>

      <div className="card">
        <h2>Sampled frames <span className="muted" style={{ fontWeight: 400 }}>· {frames?.length ?? 0} selected (not every frame)</span></h2>
        <div className="frames-strip">
          {(frames ?? []).map((f) => (
            <div key={f.id} className={`frame-thumb ${nearestFrame?.id === f.id ? "active" : ""}`} onClick={() => { setFrameSel(f.id); seek(f.timestamp_sec); }}>
              <img src={`/api/frames/${f.id}/image`} loading="lazy" alt={`frame ${f.timestamp_sec}`} />
              <div className="cap">{fmtTs(f.timestamp_sec)} · {f.classification?.label} {f.classification ? `(${f.classification.confidence})` : ""}<br />
                <span className="muted">{(f.reason_selected ?? []).filter((r: string) => !r.startsWith("concept_times")).join(", ")}</span></div>
            </div>
          ))}
        </div>
      </div>
      {fdetail && <div className="card">
        <div style={{ display: "flex", justifyContent: "space-between" }}><h2>Frame {fmtTs(fdetail.timestamp_sec)} analysis</h2><button onClick={() => setFrameSel(null)}>Close</button></div>
        <div className="grid g2">
          <div><img src={`/api/frames/${fdetail.id}/image`} style={{ width: "100%", borderRadius: 6 }} />
            <div className="kv" style={{ marginTop: 8 }}>
              <div>classification</div><div>{fdetail.classification?.label} · chart={String(fdetail.classification?.is_chart)} · conf {fdetail.classification?.confidence}</div>
              <div>chart bbox</div><div className="mono">{JSON.stringify(fdetail.classification?.chart_bbox)}</div>
              <div>price calibration</div><div className="mono">{fdetail.classification?.price_calibration ? `R²=${fdetail.classification.price_calibration.r2} n=${fdetail.classification.price_calibration.n_points} conf=${fdetail.classification.price_calibration.confidence}` : "none"}</div>
              <div>regions</div><div className="mono">{Object.keys(fdetail.classification?.regions ?? {}).join(", ")}</div>
            </div></div>
          <div>
            <h3>Detections ({fdetail.detections.length})</h3>
            <table><tbody>{fdetail.detections.slice(0, 30).map((d: any) => <tr key={d.id}><td>{d.kind}</td><td><Conf v={d.confidence} /></td>
              <td className="mono" style={{ fontSize: 11 }}>{JSON.stringify(d.attributes).slice(0, 120)}</td></tr>)}</tbody></table>
            <h3 style={{ marginTop: 10 }}>OCR ({fdetail.ocr.length}) — evidence, not ground truth</h3>
            <table><tbody>{fdetail.ocr.filter((o: any) => o.field).slice(0, 30).map((o: any) => <tr key={o.id}><td className="mono">{o.text}</td><td>{o.field}</td><td><Conf v={o.confidence} /></td></tr>)}</tbody></table>
          </div>
        </div>
      </div>}

      <div className="grid g2">
        <div className="card table-wrap"><h2>Extracted events</h2>
          <table><thead><tr><th>Time</th><th>Type</th><th>Dir</th><th title="Heuristic extraction score, uncalibrated">Score</th><th>Sources</th></tr></thead>
            <tbody>{(tl?.events ?? []).map((e: any) => <tr key={e.id}><td><Ts t={e.timestamp_sec} onSeek={seek} /></td>
              <td><Link to={`/events?id=${e.id}`}>{e.type}</Link></td><td><Dir d={e.direction} /></td><td><Conf v={e.confidence} /></td>
              <td className="muted">{(e.sources ?? []).join("+")}</td></tr>)}</tbody></table>
        </div>
        <div className="card"><h2>Rules stated (claims)</h2>
          {(tl?.claims ?? []).map((c: any) => <div key={c.id} style={{ marginBottom: 12 }}>
            <Ts t={c.start_sec} onSeek={seek} /> <Badge s={c.claim_type.toUpperCase()} /> <Conf v={c.confidence} />
            <div className="quote">“{c.quote}”</div>
            <div className="interp"><b>Interpretation</b> (not a quote): IF {c.normalized_rule?.if?.map((x: any) => `${x.concept}${x.direction ? `(${x.direction})` : ""}`).join(" AND ") || "—"}
              {c.normalized_rule?.if_not?.length ? ` AND NOT ${c.normalized_rule.if_not.map((x: any) => x.concept).join(", ")}` : ""} → THEN {c.normalized_rule?.then?.map((x: any) => x.concept).join(", ") || "—"}</div>
          </div>)}
          {tl && !tl.claims.length && <div className="muted">No explicit rules detected.</div>}
          <h3 style={{ marginTop: 10 }}>Sequences</h3>
          {(tl?.sequences ?? []).map((s: any) => <div key={s.id} className="mono" style={{ fontSize: 12 }}><Ts t={s.start_sec} onSeek={seek} /> {s.signature.replaceAll(">", " → ")}</div>)}
        </div>
      </div>
      <div className="card"><h2>Pipeline</h2>
        <table><thead><tr><th>Stage</th><th>Status</th><th className="num">Seconds</th><th>Provider / model</th><th className="num">Cost</th><th>Stats</th></tr></thead>
          <tbody>{v.pipeline.map((r: any) => <tr key={r.id}><td>{r.stage}</td><td><Badge s={r.status} /></td><td className="num">{r.duration_sec?.toFixed(2)}</td>
            <td className="muted">{[r.provider, r.model].filter(Boolean).join(" / ")}</td><td className="num">{r.est_cost_usd ? `$${r.est_cost_usd.toFixed(4)}` : ""}</td>
            <td className="mono" style={{ fontSize: 11 }}>{r.message ? r.message.split("\n")[0].slice(0, 120) : JSON.stringify(r.stats).slice(0, 140)}</td></tr>)}</tbody></table>
        {v.meta?.inferred && <><h3 style={{ marginTop: 10 }}>Inferred context</h3><Json v={v.meta.inferred} /></>}
      </div>
    </>
  );
}
