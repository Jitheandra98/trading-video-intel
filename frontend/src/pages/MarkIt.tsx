import { useMemo, useState } from "react";
import { api } from "../api";
import { Err, useApi } from "../components/ui";

type Json = any; // eslint-disable-line @typescript-eslint/no-explicit-any

const WORDS = ["now", "watch", "no", "wrong", "trap below", "trap above", "heavy", "fast", "breathing", "exhausted"];

function Chart({ candles, marks, sel, onPick }: { candles: Json[]; marks: Json[]; sel: number | null; onPick: (t: number) => void }) {
  const W = 1100, H = 380, pad = 30;
  const lo = Math.min(...candles.map((c) => c.l)), hi = Math.max(...candles.map((c) => c.h));
  const y = (p: number) => pad + (H - 2 * pad) * (1 - (p - lo) / Math.max(hi - lo, 1e-9));
  const step = (W - 2 * pad) / Math.max(candles.length, 1);
  const marked = new Map<number, string[]>();
  marks.forEach((m) => marked.set(m.t, [...(marked.get(m.t) ?? []), m.word]));
  return <svg viewBox={`0 0 ${W} ${H}`} style={{ width: "100%", background: "var(--surface, #111)", borderRadius: 6 }}>
    {candles.map((c, i) => {
      const x = pad + i * step + step / 2, up = c.c >= c.o;
      const col = up ? "var(--good, #2e9d5b)" : "var(--bad, #d0453a)";
      const et = new Date(c.t).toLocaleTimeString("en-US", { timeZone: "America/New_York", hour: "2-digit", minute: "2-digit", hour12: false });
      return <g key={c.t} onClick={() => onPick(c.t)} style={{ cursor: "pointer" }}>
        <rect x={x - step / 2} y={pad} width={step} height={H - 2 * pad} fill={sel === c.t ? "rgba(120,160,255,.18)" : "transparent"} />
        <line x1={x} x2={x} y1={y(c.h)} y2={y(c.l)} stroke={col} strokeWidth={1} />
        <rect x={x - Math.max(step * 0.35, 0.6)} width={Math.max(step * 0.7, 1.2)} y={y(Math.max(c.o, c.c))}
          height={Math.max(Math.abs(y(c.o) - y(c.c)), 1)} fill={col} />
        {marked.has(c.t) && <text x={x} y={y(c.h) - 6} fontSize={10} textAnchor="middle" fill="var(--text-primary, #eee)">{marked.get(c.t)!.join(", ")}</text>}
        {i % 24 === 0 && <text x={x} y={H - 8} fontSize={10} textAnchor="middle" fill="var(--text-muted, #888)">{et}</text>}
        <title>{`${et} NY · O ${c.o} H ${c.h} L ${c.l} C ${c.c}${c.feel ? " · feels: " + c.feel : ""}${c.speed != null ? " · speed " + c.speed + "× normal" : ""}`}</title>
      </g>;
    })}
  </svg>;
}

export default function MarkIt() {
  const [date, setDate] = useState("2022-03-08");
  const [tf, setTf] = useState("5m");
  const [sel, setSel] = useState<number | null>(null);
  const [word, setWord] = useState("now");
  const [note, setNote] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const { data, error, reload, loading } = useApi<Json>(`/api/mark/day?date=${date}&tf=${tf}`, [date, tf]);
  const sum = useApi<Json>("/api/mark/summary", [data]);
  const selC = useMemo(() => (data?.candles ?? []).find((c: Json) => c.t === sel), [data, sel]);
  async function save() {
    if (sel == null) return;
    setErr(null);
    try { await api.post("/api/mark", { date, tf, t: sel, word, note }); setNote(""); reload(); sum.reload(); }
    catch (e: Json) { setErr(e.message); }
  }
  return <>
    <div className="page-head"><div><h1>Mark it</h1>
      <div className="muted">Teach the engine what you see. Pick a day, click a candle, choose your word (or type your own) and save.
        Each mark stores the measured market at that candle, so your words turn into numbers the engine can learn. Days from July 2023 on are locked.</div></div></div>
    <Err e={error || err} />
    <div className="filters">
      <label>Day (NY) <input type="date" value={date} max="2023-06-30" onChange={(e) => { setDate(e.target.value); setSel(null); }} /></label>
      <label>Candles <select value={tf} onChange={(e) => setTf(e.target.value)}><option>1m</option><option>5m</option><option>15m</option></select></label>
    </div>
    {loading && <div className="muted">Loading the day… (the first load measures 11 years of candles, about 5 seconds)</div>}
    {data?.candles && <Chart candles={data.candles} marks={data.marks ?? []} sel={sel} onPick={setSel} />}
    <div className="card" style={{ marginTop: 10 }}>
      <div style={{ fontSize: 13 }}>{selC ? <>Selected {new Date(selC.t).toLocaleString("en-US", { timeZone: "America/New_York" })} NY · close {selC.c}
        {selC.feel ? <> · engine feels <b>{selC.feel}</b></> : null}{selC.speed != null ? <> · {selC.speed}× normal speed</> : null}</> : "Click a candle."}</div>
      <div className="filters">
        {WORDS.map((w) => <button key={w} className={word === w ? "primary" : ""} onClick={() => setWord(w)}>{w}</button>)}
        <input placeholder="your own word" value={WORDS.includes(word) ? "" : word} onChange={(e) => setWord(e.target.value)} style={{ width: 140 }} />
        <input placeholder="note (optional)" value={note} onChange={(e) => setNote(e.target.value)} style={{ width: 220 }} />
        <button className="primary" disabled={sel == null || !word} onClick={save}>Save mark</button>
      </div>
      {(data?.marks ?? []).length > 0 && <ul style={{ fontSize: 12.5 }}>{data.marks.map((m: Json) => <li key={`${m.t}-${m.word}`}>
        {m.time_ny} · <b>{m.word}</b>{m.note ? ` — ${m.note}` : ""} · engine felt {m.feel || "nothing special"} · speed {m.state?.speed}×
        <button style={{ marginLeft: 6 }} onClick={async () => { await api.del(`/api/mark?date=${m.date}&t=${m.t}&word=${encodeURIComponent(m.word)}`); reload(); sum.reload(); }}>remove</button></li>)}</ul>}
    </div>
    {sum.data && <div className="card" style={{ marginTop: 10 }}>
      <h2>What your words look like in numbers</h2>
      <div className="muted" style={{ fontSize: 12 }}>{sum.data.marks} marks on {sum.data.days} days. Speed = candle range ÷ normal for that time of day; pos = where it closed (0 low, 1 high); body = body share of the range.</div>
      <table className="table"><thead><tr><th>Your word</th><th>Marks</th><th>Days</th><th>Speed</th><th>Close pos</th><th>Body</th><th>Up wick</th><th>Down wick</th><th>Engine's feeling then</th></tr></thead>
        <tbody>{sum.data.words.map((w: Json) => <tr key={w.word}><td><b>{w.word}</b></td><td>{w.n}</td><td>{w.days}</td>
          <td>{w.median_state.speed}</td><td>{w.median_state.pos}</td><td>{w.median_state.bfrac}</td><td>{w.median_state.up_w}</td><td>{w.median_state.dn_w}</td>
          <td>{Object.entries(w.feels).map(([k, v]) => `${k} ${v}`).join(", ")}</td></tr>)}</tbody></table>
      <div className="notice">Learning your "now": {sum.data.model.ready
        ? <>tested on {sum.data.model.days_tested} days it never saw — {Math.round(100 * sum.data.model.agreement)}% of its calls land within 1 candle of yours (chance ≈ {Math.round(100 * sum.data.model.chance)}%).</>
        : <>needs {sum.data.model.need}.</>}</div>
    </div>}
  </>;
}
