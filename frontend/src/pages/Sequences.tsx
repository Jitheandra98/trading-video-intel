import { Err, Ts, useApi } from "../components/ui";

export default function Sequences() {
  const { data: pat, error } = useApi("/api/sequences/patterns");
  const { data: seqs } = useApi<any[]>("/api/sequences");
  const { data: rules } = useApi("/api/claims/association-rules?min_support=0.01&min_confidence=0.2");
  return (
    <>
      <div className="page-head"><div><h1>Sequence Explorer</h1>
        <div className="muted">Recurring event chains in narration. Support = number of videos expressing a pattern — a source of hypotheses, not evidence of edge.</div></div></div>
      <Err e={error} />
      <div className="grid g2">
        <div className="card table-wrap"><h2>Frequent ordered sub-sequences</h2>
          <table><thead><tr><th>Pattern</th><th className="num">Videos</th><th className="num">Sequences</th></tr></thead>
            <tbody>{(pat?.frequent_subsequences ?? []).map((p: any, i: number) => <tr key={i}><td className="mono">{p.pattern.join(" → ")}</td>
              <td className="num">{p.video_support}</td><td className="num">{p.sequence_support}</td></tr>)}</tbody></table>
        </div>
        <div className="card table-wrap"><h2>Concept association rules (from stated rules)</h2>
          <table><thead><tr><th>If</th><th>Then</th><th className="num">Support</th><th className="num">Confidence</th><th className="num">Lift</th></tr></thead>
            <tbody>{(rules?.rules ?? []).map((r: any, i: number) => <tr key={i}><td>{r.if}</td><td>{r.then}</td><td className="num">{r.support}</td>
              <td className="num">{r.confidence}</td><td className="num">{r.lift}</td></tr>)}</tbody></table>
          <div className="muted" style={{ fontSize: 12 }}>{rules?.transactions ?? 0} claims analysed. With few videos, lift ≈ 1 everywhere — needs scale to mean anything.</div>
        </div>
      </div>
      <div className="card table-wrap"><h2>All extracted sequences</h2>
        <table><thead><tr><th>Video / time</th><th>Signature</th><th>Gaps (s)</th><th className="num">Min conf</th></tr></thead>
          <tbody>{(seqs ?? []).map((s) => <tr key={s.id}><td><Ts videoId={s.video_id} t={s.start_sec} /></td>
            <td className="mono" style={{ fontSize: 12 }}>{s.signature.replaceAll(">", " → ")}</td><td className="mono muted">{s.timings.join(", ")}</td>
            <td className="num">{s.confidence}</td></tr>)}</tbody></table>
      </div>
    </>
  );
}
