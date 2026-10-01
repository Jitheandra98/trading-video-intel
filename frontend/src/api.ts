// Thin API client. Types are intentionally loose (Record) except where pages rely on structure.
export type Json = any; // eslint-disable-line @typescript-eslint/no-explicit-any

async function req(path: string, init?: RequestInit): Promise<Json> {
  const r = await fetch(path, init);
  if (!r.ok) {
    let msg = `${r.status} ${r.statusText}`;
    try { const j = await r.json(); msg = j.detail ? (typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail)) : msg; } catch { /* ignore */ }
    throw new Error(msg);
  }
  return r.json();
}

export const api = {
  get: (p: string) => req(p),
  post: (p: string, body: unknown) => req(p, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }),
  upload: (p: string, form: FormData) => req(p, { method: "POST", body: form }),
  del: (p: string) => req(p, { method: "DELETE" }),
};

export function fmtTs(sec: number | null | undefined): string {
  if (sec == null || isNaN(sec)) return "--:--";
  const s = Math.max(0, sec);
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), r = (s % 60);
  const mm = String(m).padStart(2, "0"), ss = r.toFixed(1).padStart(4, "0");
  return h ? `${h}:${mm}:${ss}` : `${mm}:${ss}`;
}

export function fmtNum(v: number | null | undefined, d = 2): string {
  return v == null || isNaN(v) ? "—" : v.toFixed(d);
}

export function fmtPct(v: number | null | undefined, d = 1): string {
  return v == null ? "—" : `${(v * 100).toFixed(d)}%`;
}
