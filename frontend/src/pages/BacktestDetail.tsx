import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { fmtNum, fmtPct } from "../api";
import { Funnel, LineChart, SignedBars } from "../components/charts";
import { Badge, Err, Json, Tile, useApi } from "../components/ui";

export default function BacktestDetail() {
  const { id } = useParams();
  const { data: b, error } = useApi(`/api/backtests/${id}`);
  const [showOcc, setShowOcc] = useState(false);
  if (error) return <Err e={error} />;
  if (!b) return <div className="muted">Loading…</div>;
  const r = b.results, s = r.summary, cmp = r.baseline_comparison, rob = b.robustness;
  const traded = b.occurrences.filter((o: any) => o.qualified);
  const eq = r.equity_curve_r.map((y: number, i: number) => ({ x: i + 1, y, label: traded[i]?.entry_time?.slice(0, 16).replace("T", " ") ?? `#${i + 1}` }));
  const ci = s.expectancy_r_ci95 ?? {};
  return (
    <>
      <div className="page-head"><div><h1>Experiment {b.id}</h1>
        <div className="muted">{r.dataset.symbol} {r.dataset.timeframe} · {r.dataset.bars} bars · {r.dataset.start.slice(0, 10)} → {r.dataset.end.slice(0, 10)} · {b.code_version}
          {b.hypothesis_id && <> · <Link to={`/hypotheses/${b.hypothesis_id}`}>hypothesis</Link></>}</div></div>
        <Badge s={b.verdict} /></div>
      <div className="notice">Machine verdict <b>{b.verdict.replaceAll("_", " ").toLowerCase()}</b>: {(s.verdict_reasons ?? []).join("; ")}. {r.disclaimer}</div>
      <div className="card"><div className="mono" style={{ fontSize: 12.5 }}>{r.spec_description}</div></div>

      <div className="tiles">
        <Tile label="anchor occurrences" value={s.anchors} />
        <Tile label="qualified trades" value={s.qualified} />
        <Tile label="target first" value={s.target_first} />
        <Tile label="stop first (incl. ambiguous)" value={`${s.stop_first + s.ambiguous_scored_as_stop}`} hint={`${s.ambiguous_scored_as_stop} same-bar ambiguous scored as losses`} />
        <Tile label="neither within horizon" value={s.neither_within_horizon} />
        <Tile label="target-first rate (95% CI)" value={<>{fmtPct(s.target_first_rate)}<div className="muted" style={{ fontSize: 12 }}>{fmtPct(s.target_first_rate_ci95?.[0])}–{fmtPct(s.target_first_rate_ci95?.[1])}</div></>} />
        <Tile label="baseline target-first" value={fmtPct(cmp.baseline_target_first_rate)} hint="same direction, stop (ATR) and R target at random bars passing only the filters" />
        <Tile label="expectancy R (95% CI)" value={<>{fmtNum(s.expectancy_r)}<div className="muted" style={{ fontSize: 12 }}>{fmtNum(ci.low)} to {fmtNum(ci.high)}</div></>} />
        <Tile label="median R" value={fmtNum(s.median_r)} />
        <Tile label="avg MAE / MFE (R)" value={`${fmtNum(s.avg_mae_r)} / ${fmtNum(s.avg_mfe_r)}`} />
        <Tile label="p (binomial vs baseline)" value={cmp.binomial_p_greater ?? "—"} />
        <Tile label="BH q-value (all experiments)" value={r.multiple_testing?.bh_q_value ?? "—"} hint={`${r.multiple_testing?.experiments_on_dataset} experiments on this dataset`} />
        <Tile label="effect size (Cohen's h)" value={cmp.cohens_h ?? "—"} />
        <Tile label="max drawdown (R)" value={fmtNum(s.max_drawdown_r)} />
      </div>

      <div className="grid g2">
        <div className="card"><h2>Condition funnel</h2><Funnel rows={r.funnel ?? []} /></div>
        <div className="card"><h2>Cumulative R by trade</h2>
          {eq.length ? <LineChart points={eq} yLabel="R" /> : <div className="muted">No trades.</div>}
          <div className="muted" style={{ fontSize: 12 }}>Outcome-in-R sequence, not a P&L simulation (no costs/slippage modelled).</div></div>
      </div>
      <div className="grid g2">
        <div className="card"><h2>In-sample vs out-of-sample (expectancy R)</h2>
          <SignedBars data={["train", "valid", "test"].map((k) => ({ label: k, value: r.by_split[k]?.expectancy_r ?? null, n: r.by_split[k]?.qualified }))} />
          <table><thead><tr><th>Split</th><th className="num">Trades</th><th className="num">Target-first</th><th className="num">Expectancy</th></tr></thead>
            <tbody>{["train", "valid", "test"].map((k) => <tr key={k}><td>{k}</td><td className="num">{r.by_split[k]?.qualified}</td>
              <td className="num">{fmtPct(r.by_split[k]?.target_first_rate)}</td><td className="num">{fmtNum(r.by_split[k]?.expectancy_r)}R</td></tr>)}</tbody></table>
          <div className="muted" style={{ fontSize: 12 }}>{r.split_definition}</div></div>
        <div className="card"><h2>Parameter sensitivity · <span className="mono" style={{ fontWeight: 400 }}>{rob.sensitivity?.path}</span></h2>
          {rob.sensitivity && <SignedBars data={rob.sensitivity.grid.map((g: any) => ({ label: String(g.value), value: g.expectancy_r, n: g.qualified }))}
            highlight={String(rob.sensitivity.base_value)} note="expectancy R per parameter value" />}
          <div className="muted" style={{ fontSize: 12 }}>Outlined bar = tested value. A lone positive bar between non-positive neighbours is flagged as possible overfitting.</div>
          {(rob.sensitivity?.flags ?? []).map((f: string) => <div key={f} className="notice">{f}</div>)}</div>
      </div>
      <div className="grid g2">
        <div className="card"><h2>Walk-forward ({rob.walk_forward?.folds?.length} folds)</h2>
          {rob.walk_forward && <>
            <table><thead><tr><th>Fold</th><th>Chosen value</th><th className="num">IS expectancy</th><th className="num">OOS trades</th><th className="num">OOS expectancy</th></tr></thead>
              <tbody>{rob.walk_forward.folds.map((f: any) => <tr key={f.fold}><td>{f.fold}</td><td className="mono">{JSON.stringify(f.chosen_value)}</td>
                <td className="num">{fmtNum(f.in_sample_expectancy_r)}</td><td className="num">{f.oos_qualified}</td><td className="num">{fmtNum(f.oos_expectancy_r)}</td></tr>)}</tbody></table>
            <div className="kv" style={{ marginTop: 8 }}><div>aggregate OOS expectancy</div><div>{fmtNum(rob.walk_forward.oos_summary.expectancy_r)}R over {rob.walk_forward.oos_summary.qualified} trades</div>
              <div>OOS / IS ratio</div><div>{rob.walk_forward.oos_degradation ?? "—"}</div><div>parameter stable across folds</div><div>{String(rob.walk_forward.parameter_stable)}</div></div></>}</div>
        <div className="card"><h2>Monte Carlo drawdown & baseline</h2>
          <div className="kv">{Object.entries(rob.monte_carlo_drawdown ?? {}).map(([k, v]) => <><div key={k}>{k}</div><div>{String(v)}</div></>)}</div>
          <h3 style={{ marginTop: 10 }}>Baseline comparison</h3><Json v={cmp} />
          {(rob.flags ?? []).map((f: string) => <div key={f} className="notice">{f}</div>)}</div>
      </div>
      <div className="card table-wrap"><h2>Occurrences <button onClick={() => setShowOcc(!showOcc)}>{showOcc ? "hide" : `show ${b.occurrences.length}`}</button></h2>
        {showOcc && <table><thead><tr><th>Anchor</th><th>Entry</th><th>Split</th><th>Outcome</th><th className="num">Entry</th><th className="num">Stop</th><th className="num">Target</th><th className="num">R</th><th className="num">MAE</th><th className="num">MFE</th><th className="num">Bars</th></tr></thead>
          <tbody>{b.occurrences.map((o: any) => <tr key={o.id}><td className="mono">{o.anchor_time.slice(0, 16)}</td><td className="mono">{o.entry_time?.slice(0, 16) ?? ""}</td><td>{o.split}</td>
            <td><Badge s={o.outcome} /></td><td className="num">{fmtNum(o.entry)}</td><td className="num">{fmtNum(o.stop)}</td><td className="num">{fmtNum(o.target)}</td>
            <td className="num">{fmtNum(o.r_multiple)}</td><td className="num">{fmtNum(o.mae_r)}</td><td className="num">{fmtNum(o.mfe_r)}</td><td className="num">{o.bars_to_outcome ?? ""}</td></tr>)}</tbody></table>}
      </div>
    </>
  );
}
