import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, fmtTs } from "../api";
import { Badge, Err, useApi } from "../components/ui";

export default function Videos() {
  const { data, error, reload } = useApi<any[]>("/api/videos");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const { data: urlJobs, reload: reloadJobs } = useApi<Record<string, any>>("/api/jobs");
  const jobsActive = Object.values(urlJobs ?? {}).some((j: any) => ["queued", "running"].includes(j.state));
  const running = jobsActive || (data ?? []).some((v) => v.job && ["queued", "running"].includes(v.job.state));
  useEffect(() => { if (!running) return; const t = setInterval(() => { reload(); reloadJobs(); }, 2500); return () => clearInterval(t); }, [running]); // eslint-disable-line
  const [url, setUrl] = useState("");
  const [limit, setLimit] = useState(10);
  const [urlSymbol, setUrlSymbol] = useState("");

  async function submitUrl(e: React.FormEvent) {
    e.preventDefault();
    setMsg(null);
    try {
      await api.post("/api/videos/url", { url, limit, symbol: urlSymbol || null, process: true });
      setMsg("Link queued — downloading, then processing each video."); setUrl(""); reloadJobs();
    } catch (err: any) { setMsg(err.message); }
  }

  async function upload(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    setBusy(true); setMsg(null);
    try {
      const r = await api.upload("/api/videos", form);
      setMsg(r.duplicate ? `Already ingested as ${r.video.id}` : `Ingested ${r.video.id}; processing queued.`);
      (e.target as HTMLFormElement).reset();
      reload();
    } catch (err: any) { setMsg(err.message); } finally { setBusy(false); }
  }

  return (
    <>
      <div className="page-head"><h1>Videos</h1></div>
      <Err e={error} />
      <form className="card filters" onSubmit={submitUrl}>
        <label style={{ flex: 1, minWidth: 280 }}>YouTube link — video, playlist or channel
          <input value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://www.youtube.com/watch?v=… or /@channel/videos" required /></label>
        <label>Max videos<input type="number" min={1} max={200} value={limit} onChange={(e) => setLimit(+e.target.value)} style={{ width: 70 }} /></label>
        <label>Symbol<input value={urlSymbol} onChange={(e) => setUrlSymbol(e.target.value.toUpperCase())} placeholder="XAUUSD" size={8} /></label>
        <button className="primary">Ingest link</button>
      </form>
      {Object.entries(urlJobs ?? {}).reverse().slice(0, 5).map(([id, j]: [string, any]) => (
        <div key={id} className="card" style={{ fontSize: 13 }}>
          <b>{j.state}</b> · <span className="mono">{j.url}</span>
          {j.stage && j.state === "running" && <span className="muted"> · {j.stage}{j.index ? ` ${j.index}/${j.of}` : ""}{j.title ? ` · ${j.title}` : ""}{j.count != null && j.stage === "resolved" ? ` · ${j.count} videos found` : ""}</span>}
          {j.error && <div className="notice">{j.error}</div>}
          {(j.results ?? []).map((r: any) => <div key={r.platform_id} className="muted">{r.status} · {r.video_id ? <Link to={`/videos/${r.video_id}`}>{r.title}</Link> : r.title} {r.error ?? r.reason ?? ""}</div>)}
        </div>))}
      <form className="card filters" onSubmit={upload}>
        <label>Video (.mp4 .mov .mkv .webm)<input type="file" name="file" accept=".mp4,.mov,.mkv,.webm" required /></label>
        <label>Symbol<input name="symbol" placeholder="XAUUSD" size={8} /></label>
        <label>Timeframe<input name="timeframe" placeholder="5m" size={5} /></label>
        <label>Creator<input name="creator" size={12} /></label>
        <label>Title<input name="title" size={20} /></label>
        <label>Source / URL<input name="source" size={18} /></label>
        <button className="primary" disabled={busy}>{busy ? "Uploading…" : "Ingest & process"}</button>
        {msg && <span className="secondary">{msg}</span>}
      </form>
      <div className="card table-wrap">
        <table>
          <thead><tr><th>Title</th><th>Status</th><th>Job</th><th className="num">Duration</th><th>Symbol</th><th className="num">Frames</th><th className="num">Events</th><th className="num">Rules</th><th>Imported</th></tr></thead>
          <tbody>
            {(data ?? []).map((v) => (
              <tr key={v.id}>
                <td><Link to={`/videos/${v.id}`}>{v.title || v.filename}</Link><div className="muted mono">{v.id}</div></td>
                <td><Badge s={v.status} /></td>
                <td className="muted">{v.job ? `${v.job.state}${v.job.stage ? ` · ${v.job.stage}` : ""}` : ""}</td>
                <td className="num">{fmtTs(v.duration_sec)}</td>
                <td>{v.symbol || <span className="muted">{v.meta?.inferred?.symbol ? `${v.meta.inferred.symbol} (inferred)` : "—"}</span>}</td>
                <td className="num">{v.frames}</td><td className="num">{v.events}</td><td className="num">{v.claims}</td>
                <td className="muted">{v.imported_at?.slice(0, 16).replace("T", " ")}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {data && !data.length && <div className="muted">No videos yet — upload one above or use <code>tvie ingest PATH --process</code>.</div>}
      </div>
    </>
  );
}
