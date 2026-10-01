import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, fmtTs } from "../api";
type Json = any; // eslint-disable-line @typescript-eslint/no-explicit-any

export function useApi<T = Json>(path: string | null, deps: unknown[] = []): { data: T | null; error: string | null; loading: boolean; reload: () => void } {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [tick, setTick] = useState(0);
  useEffect(() => {
    if (!path) return;
    let alive = true;
    setLoading(true);
    api.get(path).then((d) => { if (alive) { setData(d); setError(null); } })
      .catch((e) => alive && setError(String(e.message || e)))
      .finally(() => alive && setLoading(false));
    return () => { alive = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [path, tick, ...deps]);
  return { data, error, loading, reload: () => setTick((t) => t + 1) };
}

export function Tile({ label, value, hint }: { label: string; value: React.ReactNode; hint?: string }) {
  return <div className="tile" title={hint}><div className="v">{value}</div><div className="l">{label}</div></div>;
}

const STATUS_CLASS: Record<string, string> = {
  COMPLETED: "good", PARTIAL: "warn", FAILED: "bad", PROCESSING: "info", QUEUED: "", CACHED: "good", SKIPPED: "",
  READY_FOR_TEST: "info", DISCOVERED: "", TESTING: "info", SUPPORTED: "good", REJECTED: "bad", INCONCLUSIVE: "warn",
  FORWARD_TEST: "good", CANDIDATE_SUPPORT: "good", EVIDENCE_AGAINST: "bad", NO_DETECTABLE_EDGE: "warn",
  INSUFFICIENT_SAMPLE: "warn", FAITHFUL: "good", BLOCKED: "warn", HUMAN_VERIFIED: "good", HUMAN_CORRECTED: "info", HUMAN_REJECTED: "bad", AI_GENERATED: "",
};
const STATUS_ICON: Record<string, string> = { good: "✓", warn: "!", bad: "✕", info: "•", "": "" };

export function Badge({ s }: { s: string | null | undefined }) {
  if (!s) return null;
  const c = STATUS_CLASS[s] ?? "";
  return <span className={`badge ${c}`}>{STATUS_ICON[c]} {s.replace(/_/g, " ").toLowerCase()}</span>;
}

export function Conf({ v, title }: { v: number | null | undefined; title?: string }) {
  if (v == null) return <span className="muted">—</span>;
  return <span className="conf" title={title ?? "Heuristic score (0–1), uncalibrated — not a probability"}><span className="bar"><span style={{ width: `${Math.round(v * 100)}%` }} /></span>{v.toFixed(2)}</span>;
}

export function Dir({ d }: { d: string | null | undefined }) {
  if (!d) return <span className="muted">—</span>;
  const bull = ["BULLISH", "long", "bullish", "LONG"].includes(d);
  const bear = ["BEARISH", "short", "bearish", "SHORT"].includes(d);
  const cls = bull ? "dir-bull" : bear ? "dir-bear" : "";
  const arrow = bull ? "▲ " : bear ? "▼ " : "";
  return <span className={cls}>{arrow}{d.replace(/_/g, "-").toLowerCase()}</span>;
}

/** Clickable timestamp: opens the video at that time (evidence inspection). */
export function Ts({ videoId, t, onSeek }: { videoId?: string | null; t: number | null | undefined; onSeek?: (t: number) => void }) {
  if (t == null) return null;
  if (onSeek) return <span className="ts" onClick={() => onSeek(t)} title="Seek video">{fmtTs(t)}</span>;
  return <Link className="ts" to={`/videos/${videoId}?t=${t.toFixed(2)}`} title="Open video at this moment">{fmtTs(t)}</Link>;
}

export function Err({ e }: { e: string | null }) {
  return e ? <div className="notice">⚠ {e}</div> : null;
}

export function Json({ v }: { v: unknown }) {
  return <pre className="pre">{JSON.stringify(v, null, 2)}</pre>;
}
