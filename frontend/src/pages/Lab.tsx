import { useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, fmtPct } from "../api";
import { FanChart, HeatTable, LineChart, SignedBars, WholeChart } from "../components/charts";
import { Err, useApi } from "../components/ui";

type Json = any; // eslint-disable-line @typescript-eslint/no-explicit-any

const usd = (v: number | null | undefined, d = 2) => (v == null ? "—" : `${v >= 0 ? "+" : "−"}$${Math.abs(v).toLocaleString(undefined, { minimumFractionDigits: d, maximumFractionDigits: d })}`);
const usd0 = (v: number | null | undefined) => usd(v, 0);
/** plain amount (stake, stop, account): no plus sign, true minus for negatives */
const money = (v: number | null | undefined, d = 0) => (v == null ? "—" : `${v < 0 ? "−" : ""}$${Math.abs(v).toLocaleString(undefined, { minimumFractionDigits: d, maximumFractionDigits: d })}`);
const num = (v: number | null | undefined, d = 2) => (v == null ? "—" : v.toFixed(d));
const LEVEL: Record<string, string> = { good: "✓", info: "•", warn: "!", serious: "✕" };
const LEVEL_COLOR: Record<string, string> = { good: "var(--good)", info: "var(--accent)", warn: "var(--warn)", serious: "var(--bad)" };

function Field({ label, children, hint }: { label: string; children: React.ReactNode; hint?: string }) {
  return <label title={hint}>{label}{children}</label>;
}

function Advice({ advice }: { advice: Json }) {
  if (!advice) return null;
  return (
    <div className="card">
      {advice.verdict && <div className="notice" style={{ borderColor: LEVEL_COLOR[advice.verdict.level], fontSize: 14 }}>
        <b>{LEVEL[advice.verdict.level]} Verdict:</b> {advice.verdict.text}</div>}
      <h2>Advisor</h2>
      {advice.notes.map((n: Json, i: number) => (
        <div key={i} style={{ display: "grid", gridTemplateColumns: "22px 1fr", gap: 6, margin: "8px 0" }}>
          <span style={{ color: LEVEL_COLOR[n.level], fontWeight: 700 }} aria-label={n.level}>{LEVEL[n.level]}</span>
          <div><b>{n.title}.</b> <span className="secondary">{n.text}</span>{n.next && <div className="muted" style={{ fontSize: 12.5 }}>→ {n.next}</div>}</div>
        </div>))}
    </div>
  );
}

const ROWS: [string, (s: Json, p: Json) => string][] = [
  ["Trades", (s) => String(s.n ?? 0)],
  ["Net result", (s) => usd0(s.net_usd)],
  ["Average per trade", (s, p) => `${usd(s.avg_trade_usd)}${p?.ci_trade?.low != null ? `  (95%: ${usd(p.ci_trade.low)} … ${usd(p.ci_trade.high)})` : ""}`],
  ["Random-time twins, same exits", (_, p) => p?.placebo?.p == null ? "—" : `${usd(p.placebo.twin_mean)} per trade over ${p.placebo.B} random sets · rule ${p.placebo.diff >= 0 ? "better" : "worse"} by ${money(Math.abs(p.placebo.diff), 2)} (p ${num(p.placebo.p)})`],
  ["Win rate (needed to break even)", (s) => `${fmtPct(s.win_rate, 0)}${s.breakeven_win_rate != null ? ` (need ${fmtPct(s.breakeven_win_rate, 1)})` : ""}`],
  ["Before costs, per trade", (s) => usd(s.gross_avg_usd)],
  ["Profit factor", (s) => num(s.profit_factor)],
  ["Average win / loss", (s) => `${usd(s.avg_win_usd)} / ${usd(s.avg_loss_usd)}`],
  ["Max drawdown", (s) => money(s.max_drawdown_usd && -s.max_drawdown_usd)],
  ["Longest losing streak", (s) => `${s.longest_losing_streak ?? "—"} trades`],
  ["Worst day", (s) => usd0(s.worst_day_usd)],
  ["Sharpe (daily, yearly scale)", (s) => num(s.sharpe_daily_ann)],
  ["Costs paid", (s) => `${money(s.cost_usd)} (${money(s.avg_cost_usd, 2)} a trade, ${fmtPct(s.cost_share_of_stop, 0)} of the stop)`],
  ["Exits: target / stop / time", (s) => `${s.outcomes?.target ?? 0} / ${s.outcomes?.stop ?? 0} / ${s.outcomes?.time ?? 0}`],
  ["Stop + target in the same bar · stops gapped", (s) => `${fmtPct(s.ambiguous_share, 1)} · ${fmtPct(s.gap_share, 1)} (worst loss ${num(s.worst_loss_vs_stop, 1)}× the stop)`],
  ["Trades per month", (s) => num(s.trades_per_month, 1)],
];

function RunResult({ r }: { r: Json }) {
  const keys = Object.keys(r.periods);
  const years = keys.flatMap((k) => r.periods[k].by_year.map((y: Json) => ({ label: `${y.year}${k === "holdout" ? "*" : ""}`, value: y.net_usd, n: y.n })));
  const mc = r.monte_carlo, rn = mc.ruin_1y ?? {}, sd = mc.shuffle_drawdown ?? {}, sel = r.selection, dsr = sel.deflated_sharpe_dev ?? {};
  return (
    <>
      <Advice advice={r.advice} />
      <div className="card">
        <h2>Results in dollars <span className="muted" style={{ fontWeight: 400, fontSize: 13 }}>· {r.exit.contracts} × {r.instrument.symbol} · stop {money(r.exit.stop_usd)} · target {r.exit.target_usd ? money(r.exit.target_usd) : "none"} · time stop {r.exit.time_stop_bars} bars · exits walked on {r.dataset.execution}</span></h2>
        <div className="muted" style={{ fontSize: 12, marginBottom: 6 }}>{r.rule.label} · {r.rule.description}</div>
        {r.holdout_note && <div className="notice">{r.holdout_note}</div>}
        <div className="table-wrap"><table>
          <thead><tr><th></th>{keys.map((k) => <th key={k} className="num">{r.periods[k].label}</th>)}</tr></thead>
          <tbody>{ROWS.map(([name, f]) => <tr key={name}><td className="secondary">{name}</td>
            {keys.map((k) => <td key={k} className="num">{r.periods[k].summary.n ? f(r.periods[k].summary, r.periods[k]) : "—"}</td>)}</tr>)}</tbody>
        </table></div>
      </div>
      {r.whole?.history?.length > 0 && <div className="card">
        <h3>Whole history and forecast · {r.whole.history[0].t.slice(0, 4)} → {(r.whole.forecast?.end ?? r.whole.history[r.whole.history.length - 1].t).slice(0, 4)}</h3>
        <WholeChart whole={r.whole} fmtY={(v) => money(v)} />
        {r.whole.forecast && <div className="muted" style={{ fontSize: 12 }}>
          Forecast: 2,000 Monte Carlo paths of {r.whole.forecast.trades.toLocaleString()} trades ({r.whole.forecast.trades_per_year}/year) from {r.whole.forecast.start} to {r.whole.forecast.end},
          resampled from the develop + validate trades only. {fmtPct(r.whole.forecast.p_end_below_start, 0)} of paths end below where they start.
          It assumes the past edge continues; it cannot know the future, and after many tries the real edge is usually smaller.
          {!keys.includes("holdout") && " Open the protected holdout below to draw the ACTUAL Jul 2023 → 2026 line over this fan."}</div>}
      </div>}
      <div className="grid g2">
        {keys.map((k) => <div className="card" key={k}><h3>Equity · {r.periods[k].label}</h3>
          <LineChart points={r.periods[k].equity.map((e: Json) => ({ x: e.i, y: e.equity, label: e.t }))} fmtY={(v) => money(v)} yLabel="cumulative $" /></div>)}
      </div>
      <div className="card"><h3>Net result by year</h3>
        <SignedBars data={years} fmt={(v) => money(v)} note="net dollars per calendar year" />
        {keys.includes("holdout") && <div className="muted" style={{ fontSize: 12 }}>* protected holdout years</div>}</div>
      <div className="grid g2">
        <div className="card"><h3>Monte Carlo: the next year ({Math.round(mc.trades_per_year)} trades)</h3>
          <FanChart k={mc.equity_fan_1y.k} bands={mc.equity_fan_1y.bands} fmtY={(v) => money(v)} />
          <div className="muted" style={{ fontSize: 12 }}>2,000 resamples of these trades. {fmtPct(mc.equity_fan_1y.share_paths_ending_below_0, 0)} of the paths end the year below zero.</div></div>
        <div className="card"><h3>Account risk</h3>
          <div className="tiles">
            <div className="tile"><div className="v">{fmtPct(rn.p_half, 0)}</div><div className="l">chance a {money(r.rules.account_usd)} account halves within a year</div></div>
            <div className="tile"><div className="v">{fmtPct(rn.p_zero, 0)}</div><div className="l">chance it is wiped out</div></div>
            <div className="tile"><div className="v">{fmtPct(mc.ruin_1y_zero_edge?.p_half, 0)}</div><div className="l">chance it halves if the real edge is zero (costs still paid)</div></div>
            <div className="tile"><div className="v">{money(rn.median_end)}</div><div className="l">median account after a year (5%: {money(rn.p5_end)}, 95%: {money(rn.p95_end)})</div></div>
            <div className="tile"><div className="v">{money(sd.p95 && -sd.p95)}</div><div className="l">bad-case drawdown (95%) if the same trades came in another order; actual {money(sd.observed && -sd.observed)}</div></div>
          </div>
          <div className="muted" style={{ fontSize: 12 }}>Daily results resampled in week-long blocks, 4,000 times (the protected holdout is never used here).</div></div>
      </div>
      <div className="grid g2">
        <div className="card"><h3>Stress tests (develop + validate)</h3>
          <table><thead><tr><th>Condition</th><th className="num">Trades</th><th className="num">Avg / trade</th><th className="num">Profit factor</th></tr></thead>
            <tbody>{r.stress.map((s: Json) => <tr key={s.test}><td>{s.test}</td><td className="num">{s.n}</td><td className="num">{usd(s.avg_trade_usd)}</td><td className="num">{num(s.profit_factor)}</td></tr>)}</tbody></table></div>
        <div className="card"><h3>Counting every try</h3>
          <div className="kv">
            <div>variants tried on this {sel.family} history</div><div>{(dsr.n_trials ?? sel.n_trials_used).toLocaleString()} <span className="muted">(lab {sel.lab_trials + 1}, earlier studies ~{sel.ledger_prior_trials.toLocaleString()}; this rule {sel.rule_trials + 1})</span></div>
            <div>beats the luckiest of those tries</div><div><b>{fmtPct(dsr.dsr, 0)}</b> confidence <span className="muted">(95% needed · {fmtPct(dsr.psr, 0)} if it were the only try · {fmtPct(dsr.dsr_lab_only, 0)} counting lab tests only)</span></div>
            <div>days needed to prove it</div><div>{dsr.min_track_record_days == null || !isFinite(dsr.min_track_record_days) ? "never at this Sharpe" : `${Math.round(dsr.min_track_record_days).toLocaleString()} trading days`}</div>
            <div>holdout already seen</div><div>{sel.holdout_opened_before} time(s) for this rule or hypothesis</div>
          </div>
          <div className="muted" style={{ fontSize: 12, marginTop: 6 }}>Deflated Sharpe ratio (Bailey &amp; López de Prado): the more variants are tried, the higher the bar.</div></div>
      </div>
    </>
  );
}

function MapResult({ m }: { m: Json }) {
  const [per, setPer] = useState(m.periods[0].key);
  const S: number[] = m.stops_usd, T: (number | null)[] = m.targets_usd;
  const cell = (i: number, j: number) => m.cells[i * T.length + j];
  const o = m.overfitting, b = o.best_cell;
  const bi = S.indexOf(b.stop_usd), bj = T.findIndex((t) => (t ?? null) === (b.target_usd ?? null));
  return (
    <>
      <Advice advice={m.advice} />
      <div className="card">
        <h2>Exit map: average $ per trade after costs</h2>
        <div className="muted" style={{ fontSize: 12 }}>{m.rule.label} · {m.rule.description} · {m.signals} signals · {m.contracts} × {m.instrument.symbol} · exits walked on {m.dataset.execution}</div>
        {o.luck_line_dev != null && <div style={{ fontSize: 13, marginTop: 6 }}>Luck line: the best cell for <b>random-time entries</b> with the same exits made <b>{usd(o.luck_line_dev)}</b> a trade on {m.periods[0].label}. Cells below that are not better than luck.</div>}
        <div className="filters" style={{ marginTop: 8 }}>{m.periods.map((p: Json) => <button key={p.key} className={per === p.key ? "primary" : ""} onClick={() => setPer(p.key)}>{p.label}</button>)}</div>
        <HeatTable rows={S} cols={T} value={(i, j) => cell(i, j)[per].avg_trade_usd} highlight={[bi, bj]}
          sub={(i, j) => { const c = cell(i, j)[per]; return `${c.n} tr · ${fmtPct(c.win_rate, 0)} · twin ${usd(c.twin_avg_trade_usd)}`; }}
          rowLabel={(v) => `$${v}`} colLabel={(v) => (v == null ? "no target" : `$${v}`)} fmt={(v) => usd(v)} />
        <div className="muted" style={{ fontSize: 12, marginTop: 6 }}>Blue = made money per trade, red = lost. "twin" = random-time entries with the same exit. The outlined cell was best on {m.periods[0].label}.</div>
      </div>
      <div className="grid g2">
        <div className="card"><h3>Overfitting checks ({o.n_cells} exits tried)</h3>
          <div className="kv">
            <div>How often the best-looking exit fell to the bottom half on unseen months (PBO)</div><div><b>{fmtPct(o.pbo?.pbo, 0)}</b> <span className="muted">over {o.pbo?.n_splits ?? 0} month splits</span></div>
            <div>Any exit better than no trading? (SPA)</div><div>p = <b>{num(o.spa_dev?.p_spa)}</b> <span className="muted">(Reality Check p = {num(o.spa_dev?.p_rc)})</span></div>
            <div>Best exit beats the luckiest of all tries</div><div>{fmtPct(o.deflated_sharpe_best_dev?.dsr, 0)} confidence <span className="muted">({(o.deflated_sharpe_best_dev?.n_trials ?? 0).toLocaleString()} tries counted)</span></div>
            <div>Exits profitable in both periods</div><div>{fmtPct(o.share_cells_both_positive, 0)}</div>
          </div></div>
        <div className="card"><h3>Walk-forward: re-pick the best exit every year</h3>
          {o.walk_forward?.years?.length ? <table><thead><tr><th>Year</th><th className="num">Chosen exit</th><th className="num">Result</th><th className="num">Best in hindsight</th></tr></thead>
            <tbody>{o.walk_forward.years.map((y: Json) => <tr key={y.year}><td>{y.year}</td><td className="num">{money(y.chosen_stop_usd)} / {y.chosen_target_usd == null ? "none" : money(y.chosen_target_usd)}</td>
              <td className="num">{usd0(y.oos_net_usd)}</td><td className="num muted">{usd0(y.best_possible_usd)}</td></tr>)}
              <tr><td><b>Total</b></td><td></td><td className="num"><b>{usd0(o.walk_forward.total_oos_usd)}</b></td><td></td></tr></tbody></table>
            : <div className="muted">Needs at least 4 years of data.</div>}</div>
      </div>
    </>
  );
}


const STATUS_COLOR: Record<string, string> = { passes: "var(--good)", unproven: "var(--warn)", fails: "var(--bad)", "no trades": "var(--text-muted)" };

/** Test every hypothesis (every runnable version) with one dollar exit; ranked leaderboard with luck checks. */
function BatchPanel({ datasets }: { datasets: Json[] }) {
  const preferred = datasets.find((d) => d.symbol === "XAUUSD" && d.timeframe === "1h" && d.storage === "lake")
    ?? datasets.find((d) => d.symbol === "XAUUSD" && d.timeframe === "1h" && d.rows > 50000) ?? datasets[0];
  const [dataset, setDataset] = useState("");
  const [stop, setStop] = useState("150"), [target, setTarget] = useState("300"), [time, setTime] = useState("48"), [contracts, setContracts] = useState("1");
  const [jobId, setJobId] = useState<string | null>(null);
  const [job, setJob] = useState<Json>(null);
  const [res, setRes] = useState<Json>(null);
  const [err, setErr] = useState<string | null>(null);
  const [status, setStatus] = useState("all");
  const [q, setQ] = useState("");
  const [showAll, setShowAll] = useState(false);
  const { data: past } = useApi<Json[]>("/api/lab/runs?kind=batch&limit=10", [jobId, res?.run_id]);

  useEffect(() => {
    if (!jobId) return;
    const t = setInterval(async () => {
      try {
        const j = await api.get(`/api/lab/jobs/${jobId}`);
        setJob(j);
        if (j.state === "done") { clearInterval(t); setRes(await api.get(`/api/lab/batch/${j.run_id}`)); setJobId(null); }
        if (j.state === "error") { clearInterval(t); setErr(j.error); setJobId(null); }
      } catch (e: Json) { clearInterval(t); setErr(e.message); setJobId(null); }
    }, 2000);
    return () => clearInterval(t);
  }, [jobId]);

  async function start() {
    setErr(null); setRes(null); setJob(null);
    try {
      const r = await api.post("/api/lab/batch", { dataset_id: dataset || preferred?.id, stop_usd: Number(stop),
        target_usd: target === "" ? null : Number(target), time_stop_bars: Number(time), contracts: Number(contracts) });
      setJobId(r.job_id);
    } catch (e: Json) { setErr(e.message); }
  }
  const enough = (r: Json) => (r.dev?.n ?? 0) >= 100 && (r.val?.n ?? 0) >= 33;
  const rows: Json[] = (res?.rows ?? []).filter((r: Json) => (status === "all" || r.status === status) &&
    (!q || `${r.title} ${r.description}`.toLowerCase().includes(q.toLowerCase())))
    .slice().sort((a: Json, b: Json) => Number(enough(b)) - Number(enough(a)) || (b.robust_usd ?? -1e9) - (a.robust_usd ?? -1e9));
  const shown = showAll ? rows : rows.slice(0, 100);
  const cellUsd = (p: Json) => p?.n ? <>{usd(p.avg_trade_usd)} <span className="muted">· {p.n}</span></> : <span className="muted">—</span>;

  return (
    <>
      <div className="card">
        <h2>Test every hypothesis</h2>
        <p className="muted" style={{ marginTop: 0 }}>Runs every hypothesis — faithful, approximate, and both long and short when the source gave no direction —
          with the same dollar stop and target. Each rule is compared with random-time entries that get the same exits, and the
          significance bar rises with the number of rules tested. The protected holdout (July 2023 →) is not read.</p>
        <div className="filters">
          <label>Data<select value={dataset || preferred?.id || ""} onChange={(e) => setDataset(e.target.value)}>
            {datasets.map((d) => <option key={d.id} value={d.id}>{d.symbol} {d.timeframe} · {d.rows.toLocaleString()} bars</option>)}</select></label>
          <label>Stop $<input type="number" value={stop} onChange={(e) => setStop(e.target.value)} style={{ width: 90 }} /></label>
          <label>Target $ (blank = none)<input type="number" value={target} onChange={(e) => setTarget(e.target.value)} style={{ width: 100 }} /></label>
          <label>Time stop (bars)<input type="number" value={time} onChange={(e) => setTime(e.target.value)} style={{ width: 80 }} /></label>
          <label>Contracts<input type="number" value={contracts} onChange={(e) => setContracts(e.target.value)} style={{ width: 70 }} /></label>
          <button className="primary" disabled={!!jobId} onClick={start}>{jobId ? "Testing…" : "Test every hypothesis"}</button>
        </div>
        {job && job.state !== "done" && <div>
          <div style={{ background: "var(--surface-2)", borderRadius: 4, height: 10, maxWidth: 480 }}>
            <div style={{ width: `${job.total ? (100 * job.done) / job.total : 3}%`, height: "100%", borderRadius: 4, background: "var(--accent)" }} /></div>
          <div className="muted" style={{ fontSize: 12, marginTop: 4 }}>{job.total ? `${job.done} of ${job.total} rules` : "starting…"} — the first run on a dataset builds the signal cache (1h ≈ 3 min, 15m ≈ 20 min); later runs reuse it.</div>
        </div>}
        <Err e={err} />
        {past && past.length > 0 && !res && <div className="muted" style={{ fontSize: 12.5 }}>Earlier runs: {past.map((p) =>
          <button key={p.id} style={{ marginLeft: 6 }} onClick={async () => setRes(await api.get(`/api/lab/batch/${p.id}`))}>
            {p.created_at.slice(0, 16).replace("T", " ")} · stop {money(p.params.exit.stop_usd)} / {p.params.exit.target_usd ? money(p.params.exit.target_usd) : "no target"}</button>)}</div>}
      </div>
      {res && <div className="card">
        <h2>Leaderboard <span className="muted" style={{ fontWeight: 400, fontSize: 13 }}>· {res.n_rules} rules · {res.dataset.symbol} {res.dataset.timeframe} · stop {money(res.exit.stop_usd)} · target {res.exit.target_usd ? money(res.exit.target_usd) : "none"} · {res.exit.contracts} × {res.instrument.symbol}</span></h2>
        <div className="tiles">
          {(["passes", "unproven", "fails", "no trades"] as const).map((k) => <div key={k} className="tile" style={{ cursor: "pointer", outline: status === k ? "1px solid var(--accent)" : "none" }}
            onClick={() => setStatus(status === k ? "all" : k)}><div className="v" style={{ color: STATUS_COLOR[k] }}>{res.counts[k] ?? 0}</div><div className="l">{k}</div></div>)}
        </div>
        <div className="filters"><input placeholder="search rules…" value={q} onChange={(e) => setQ(e.target.value)} />
          <span className="muted" style={{ fontSize: 12 }}>Rules with enough trades (100+ develop, 33+ validate) first, then by the worse of the two periods (average $ per trade). Click a tile to filter by status.</span></div>
        <div className="table-wrap"><table>
          <thead><tr><th>#</th><th>Rule</th><th className="num">{res.periods.dev}<br />avg $ · trades</th><th className="num">{res.periods.val}<br />avg $ · trades</th>
            <th className="num">vs random times<br />develop · validate</th><th>Status</th></tr></thead>
          <tbody>{shown.map((r: Json, i: number) => <tr key={`${r.spec_hash}`}>
            <td className="muted">{i + 1}</td>
            <td style={{ maxWidth: 420 }}><Link to={`/lab?hypothesis=${r.hypothesis_id}&variant=${r.variant}`}>{r.title.slice(0, 90)}</Link>
              <div className="muted" style={{ fontSize: 11.5 }}>{r.label}{r.also ? ` · same rule in ${r.also} more hypotheses` : ""}</div></td>
            <td className="num">{cellUsd(r.dev)}</td><td className="num">{cellUsd(r.val)}</td>
            <td className="num">{usd(r.dev.vs_twin_usd)} · {usd(r.val.vs_twin_usd)}</td>
            <td><span style={{ color: STATUS_COLOR[r.status], fontWeight: 600 }}>{r.status}</span><div className="muted" style={{ fontSize: 11.5 }}>{r.why}</div></td>
          </tr>)}</tbody></table></div>
        {rows.length > shown.length && <button onClick={() => setShowAll(true)}>Show all {rows.length}</button>}
        <div className="muted" style={{ fontSize: 12, marginTop: 6 }}>{res.n_trials_used.toLocaleString()} lab tests counted for the significance bar · took {res.minutes} min.</div>
      </div>}
    </>
  );
}


/** One rule on every downloaded market: risk in ATR, results in R and in each market's own $. */
function AcrossMarkets({ base }: { base: () => Json }) {
  const [tf, setTf] = useState("1h");
  const [stopAtr, setStopAtr] = useState("1"), [targetR, setTargetR] = useState("2"), [time, setTime] = useState("48");
  const [mode, setMode] = useState<"usd" | "atr">("usd");
  const [stopUsd, setStopUsd] = useState("1000"), [targetUsd, setTargetUsd] = useState("75");
  const [jobId, setJobId] = useState<string | null>(null);
  const [job, setJob] = useState<Json>(null);
  const [res, setRes] = useState<Json>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    if (!jobId) return;
    const t = setInterval(async () => {
      try {
        const j = await api.get(`/api/lab/jobs/${jobId}`);
        setJob(j);
        if (j.state === "done") { clearInterval(t); setRes(await api.get(`/api/lab/across/${j.run_id}`)); setJobId(null); }
        if (j.state === "error") { clearInterval(t); setErr(j.error); setJobId(null); }
      } catch (e: Json) { clearInterval(t); setErr(e.message); setJobId(null); }
    }, 2000);
    return () => clearInterval(t);
  }, [jobId]);
  async function start() {
    setErr(null); setRes(null); setJob(null);
    try {
      const b = base();
      const r = await api.post("/api/lab/across-markets", { timeframe: tf, hypothesis_id: b.hypothesis_id, spec: b.spec, variant: b.variant,
        stop_atr: Number(stopAtr), target_r: targetR === "" ? null : Number(targetR), time_stop_bars: Number(time),
        ...(mode === "usd" ? { stop_usd: Number(stopUsd), target_usd: targetUsd === "" ? null : Number(targetUsd) } : {}) });
      setJobId(r.job_id);
    } catch (e: Json) { setErr(e.message); }
  }
  const r2 = (v: number | null | undefined) => (v == null ? "—" : `${v >= 0 ? "+" : "−"}${Math.abs(v).toFixed(3)} R`);
  return (
    <div className="card">
      <h2>Test this rule on every market</h2>
      <p className="muted" style={{ marginTop: 0 }}>A rule that captures something real should work in more than one market. Set risk in <b>dollars per contract</b> (the same $ stop
        and $ target on each market's own contract: MGC, SIL, MES, 1 FX lot, MBT…) or in <b>volatility</b> (stop = k × ATR, target = R × stop),
        which compares markets more fairly because $1,000 is a different distance on each. Results are shown in R and in each market's own dollars.
        Forex, metals, indices, oil and crypto use intraday data; stocks and ETFs use daily bars (pick 1d).</p>
      <div className="filters">
        <label>Timeframe<select value={tf} onChange={(e) => setTf(e.target.value)}>{["5m", "15m", "1h", "4h", "1d"].map((x) => <option key={x}>{x}</option>)}</select></label>
        <label>Risk set in<select value={mode} onChange={(e) => setMode(e.target.value as "usd" | "atr")}>
          <option value="usd">Dollars per contract</option><option value="atr">Volatility (ATR)</option></select></label>
        {mode === "usd" ? <>
          <label>Stop $ (per contract)<input type="number" value={stopUsd} onChange={(e) => setStopUsd(e.target.value)} style={{ width: 90 }} /></label>
          <label>Target $ (blank = none)<input type="number" value={targetUsd} onChange={(e) => setTargetUsd(e.target.value)} style={{ width: 90 }} /></label>
        </> : <>
          <label>Stop (× ATR)<input type="number" step="0.25" value={stopAtr} onChange={(e) => setStopAtr(e.target.value)} style={{ width: 80 }} /></label>
          <label>Target (× stop, blank = none)<input type="number" step="0.5" value={targetR} onChange={(e) => setTargetR(e.target.value)} style={{ width: 90 }} /></label>
        </>}
        <label>Time stop (bars)<input type="number" value={time} onChange={(e) => setTime(e.target.value)} style={{ width: 80 }} /></label>
        <span className="muted" style={{ fontSize: 11.5, alignSelf: "center" }}>{Number(time) || 0} bars × {tf} = {(() => {
          const m = ({ "5m": 5, "15m": 15, "1h": 60, "4h": 240, "1d": 1440 } as Record<string, number>)[tf] * (Number(time) || 0);
          return m >= 1440 ? `${(m / 1440).toFixed(1)} days` : `${(m / 60).toFixed(1)} hours`; })()}</span>
        <button className="primary" disabled={!!jobId} onClick={start}>{jobId ? "Testing…" : "Run on every market"}</button>
      </div>
      {job && job.state !== "done" && <div className="muted" style={{ fontSize: 12 }}>{job.total ? `${job.done} of ${job.total} markets` : "starting…"}</div>}
      {err && <div className="notice">{err}</div>}
      {res && <>
        <p style={{ margin: "6px 0" }}>Made money in the later (validate) years on <b>{res.summary.positive_in_validate} of {res.summary.markets_traded}</b> markets
          — in both periods on <b>{res.summary.positive_both}</b>, and clearly better than random entries on <b>{res.summary.beat_random_both}</b>.
          {res.summary.sign_test_p_validate != null && <> If the rule had no edge anywhere, a result this good or better would happen about {(res.summary.sign_test_p_validate * 100).toFixed(0)}% of the time (a rough guide: markets such as the USD pairs move together, so the real chance is higher).</>}</p>
        <div className="table-wrap"><table>
          <thead><tr><th>Market</th><th className="num">develop: trades · avg</th><th className="num">validate: trades · avg</th><th className="num">avg $ / trade (develop)</th><th>Result</th></tr></thead>
          <tbody>{res.rows.map((x: Json) => <tr key={x.symbol}>
            <td><b>{x.symbol}</b> <span className="muted" style={{ fontSize: 11.5 }}>{x.asset_class} · {x.instrument}</span></td>
            <td className="num">{x.dev.n} · {r2(x.dev.avg_r)}</td><td className="num">{x.val.n} · {r2(x.val.avg_r)}</td>
            <td className="num">{usd(x.dev.avg_trade_usd)}</td>
            <td style={{ color: x.status.startsWith("positive both") ? "var(--good)" : x.status === "negative" ? "var(--bad)" : "var(--text-secondary)" }}>{x.status}</td></tr>)}</tbody>
        </table></div>
      </>}
    </div>
  );
}

function ImprovePanel({ base, exit }: { base: () => Json; exit: () => Json }) {
  const [jobId, setJobId] = useState<string | null>(null);
  const [job, setJob] = useState<Json>(null);
  const [res, setRes] = useState<Json>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    if (!jobId) return;
    const t = setInterval(async () => {
      try {
        const j = await api.get(`/api/lab/jobs/${jobId}`);
        setJob(j);
        if (j.state === "done") { clearInterval(t); setRes(j.result); setJobId(null); }
        if (j.state === "error") { clearInterval(t); setErr(j.error); setJobId(null); }
      } catch (e: Json) { clearInterval(t); setErr(e.message); setJobId(null); }
    }, 2000);
    return () => clearInterval(t);
  }, [jobId]);
  async function start() {
    setErr(null); setRes(null); setJob(null);
    try { const b = base(); const r = await api.post("/api/lab/improve", { dataset_id: b.dataset_id, hypothesis_id: b.hypothesis_id,
      spec: b.spec, variant: b.variant, ...exit() }); setJobId(r.job_id); } catch (e: Json) { setErr(e.message); }
  }
  const s = res?.summary;
  return <div className="card" style={{ marginTop: 12 }}>
    <h2>Improve this rule</h2>
    <div className="muted" style={{ fontSize: 12.5 }}>Tries entry timing (wait for close / last 5 min / last 2 min), neighbouring values of every number,
      removing one condition at a time and 18 dollar exits — then a walk-forward: the best version of the previous 3 years is traded
      blind for the next year. Only those blind years count. Holdout never read. Every version tried is counted as a trial.</div>
    <div className="filters"><button className="primary" disabled={!!jobId} onClick={start}>{jobId ? `Improving… ${job?.done ?? 0}/${job?.total || "?"}` : "Improve this rule"}</button></div>
    <Err e={err} />
    {res && <>
      <div className="notice" style={{ borderColor: s?.survived ? "var(--good, #2e7d32)" : "var(--warn, #b26a00)" }}>
        <b>{s?.survived ? "Survived out of sample" : "Not proven out of sample yet"}</b> · {res.trials} versions tried · {res.seconds}s</div>
      <ul style={{ fontSize: 13 }}>{(res.report ?? []).map((l: string, i: number) => <li key={i}>{l}</li>)}</ul>
      <h3 style={{ fontSize: 14 }}>Walk-forward: what was picked each year, and how it did blind</h3>
      <table className="table"><thead><tr><th>Year</th><th>Picked</th><th>Exit</th><th>Trades</th><th>Win %</th><th>PF</th><th>$/trade</th><th>Net $</th></tr></thead>
        <tbody>{(res.walk_forward ?? []).map((p: Json) => <tr key={p.year}><td>{p.year}</td><td>{p.picked}</td><td>{p.exit}</td>
          <td>{p.test.n}</td><td>{p.test.win != null ? fmtPct(p.test.win) : ""}</td><td>{p.test.pf ?? ""}</td><td>{p.test.avg ?? ""}</td><td>{p.test.net ?? ""}</td></tr>)}</tbody></table>
      <details><summary className="secondary">Every version tried ({(res.variants ?? []).length})</summary>
        <table className="table"><thead><tr><th>Version</th><th>2012–20 trades</th><th>$/trade</th><th>PF</th><th>2021–23 trades</th><th>$/trade</th><th>PF</th></tr></thead>
          <tbody>{(res.variants ?? []).map((v: Json, i: number) => <tr key={i}><td>{v.label}{v.error ? ` (error: ${v.error})` : ""}</td>
            <td>{v.dev?.n}</td><td>{v.dev?.avg}</td><td>{v.dev?.pf}</td><td>{v.val?.n}</td><td>{v.val?.avg}</td><td>{v.val?.pf}</td></tr>)}</tbody></table></details>
    </>}
  </div>;
}

function ExitLabPanel({ base }: { base: () => Json }) {
  const [jobId, setJobId] = useState<string | null>(null);
  const [res, setRes] = useState<Json>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    if (!jobId) return;
    const t = setInterval(async () => {
      try {
        const j = await api.get(`/api/lab/jobs/${jobId}`);
        if (j.state === "done") { clearInterval(t); setRes(j.result); setJobId(null); }
        if (j.state === "error") { clearInterval(t); setErr(j.error); setJobId(null); }
      } catch (e: Json) { clearInterval(t); setErr(e.message); setJobId(null); }
    }, 2000);
    return () => clearInterval(t);
  }, [jobId]);
  async function start() {
    setErr(null); setRes(null);
    try { const b = base(); const r = await api.post("/api/lab/exit-lab", { dataset_id: b.dataset_id, hypothesis_id: b.hypothesis_id, spec: b.spec, variant: b.variant });
      setJobId(r.job_id); } catch (e: Json) { setErr(e.message); }
  }
  return <div className="card" style={{ marginTop: 12 }}>
    <h2>Exit lab</h2>
    <div className="muted" style={{ fontSize: 12.5 }}>The same entries under 8 exit styles (wide stop + small target, stepped trail, half-off then breakeven,
      next-liquidity target, flat by 16:00 NY), walked minute by minute. "Random" = the same exit on random-time entries: the part of the result the exit shape
      earns by itself. "Entry edge" = what the entries add on top. Holdout never read.</div>
    <div className="filters"><button className="primary" disabled={!!jobId} onClick={start}>{jobId ? "Running…" : "Run exit lab"}</button></div>
    <Err e={err} />
    {res && <table className="table"><thead><tr><th>Exit</th><th>2012–20 trades</th><th>$/trade</th><th>random</th><th>entry edge</th>
      <th>2021–23 trades</th><th>$/trade</th><th>random</th><th>entry edge</th><th>Max DD</th><th>Worst week</th><th>Losing run</th><th>Account needed</th></tr></thead>
      <tbody>{res.rows.map((r: Json) => <tr key={r.exit}><td>{r.exit}</td>
        <td>{r.dev.n}</td><td>{r.dev.avg}</td><td>{r.dev.random_avg}</td><td>{r.dev.entry_edge}</td>
        <td>{r.val.n}</td><td>{r.val.avg}</td><td>{r.val.random_avg}</td><td>{r.val.entry_edge}</td>
        <td>{r.risk.max_drawdown}</td><td>{r.risk.worst_week}</td><td>{r.risk.longest_losing_run}</td><td>{r.risk.account_needed}</td></tr>)}</tbody></table>}
  </div>;
}

export default function Lab() {
  const [sp, setSp] = useSearchParams();
  const { data: meta } = useApi("/api/lab/meta");
  const { data: ds } = useApi<Json[]>("/api/datasets");
  const { data: hyps } = useApi<Json[]>("/api/hypotheses");
  const { data: savedRules } = useApi<Json[]>("/api/lab/saved-rules");
  const hid = sp.get("hypothesis") ?? "";
  const mode = sp.get("mode") ?? "one";
  const urlVariant = sp.get("variant");
  const { data: variants } = useApi<Json[]>(hid ? `/api/lab/variants/${hid}` : null);
  const [filter, setFilter] = useState("");
  const [variant, setVariant] = useState("auto");
  const [useCustom, setUseCustom] = useState(false);
  const [specText, setSpecText] = useState("");
  const [savedRule, setSavedRule] = useState("");
  const [dataset, setDataset] = useState(sp.get("dataset") ?? "");
  const [instrument, setInstrument] = useState("");
  const [f, setF] = useState({ stop: 150, target: 300, time: 48, contracts: 1, comm: "", slipIn: "", slipOut: "", dailyLoss: "", dailyTarget: "", account: 2000 });
  const [oneAtATime, setOneAtATime] = useState(true);
  const [stops, setStops] = useState("25, 50, 100, 150, 250, 400");
  const [targets, setTargets] = useState("25, 50, 100, 200, 400, none");
  const [holdout, setHoldout] = useState(false);
  const [confirm, setConfirm] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [run, setRun] = useState<Json>(null);
  const [map, setMap] = useState<Json>(null);

  const longData = (ds ?? []).find((d) => d.symbol === "XAUUSD" && d.timeframe === "15m" && d.storage === "lake")
    ?? (ds ?? []).find((d) => d.symbol === "XAUUSD" && d.timeframe === "15m" && d.rows > 100000) ?? (ds ?? [])[0];
  const list = useMemo(() => (hyps ?? []).filter((h) => !filter || h.title.toLowerCase().includes(filter.toLowerCase())).slice(0, 400), [hyps, filter]);
  useEffect(() => { setVariant(urlVariant ?? "auto"); setRun(null); setMap(null); }, [hid, urlVariant]);
  useEffect(() => {
    const v = (variants ?? []).find((x) => x.key === variant) ?? (variants ?? [])[0];
    if (v) setSpecText(JSON.stringify(v.spec, null, 2));
  }, [variants, variant]);

  const dsId = dataset || longData?.id;
  const { data: stated } = useApi<Json>(hid && dsId && !useCustom ? `/api/lab/stated-exit?hypothesis_id=${hid}&dataset_id=${dsId}&variant=${variant}` : null);
  const set = (k: string) => (e: React.ChangeEvent<HTMLInputElement>) => setF({ ...f, [k]: e.target.value });
  const numOrNull = (v: string | number) => (v === "" || v == null ? null : Number(v));
  function base() {
    let spec = null;
    if (useCustom) spec = JSON.parse(specText);
    return { dataset_id: dataset || longData?.id, hypothesis_id: useCustom ? null : hid || null, spec, variant,
             instrument: instrument || null,
             costs: { commission_side: numOrNull(f.comm), slip_entry_ticks: numOrNull(f.slipIn), slip_exit_ticks: numOrNull(f.slipOut) } };
  }
  async function go(kind: "run" | "map") {
    setErr(null); setBusy(kind);
    try {
      if (kind === "run") {
        setRun(await api.post("/api/lab/run", { ...base(), stop_usd: Number(f.stop), target_usd: numOrNull(f.target),
          time_stop_bars: Number(f.time), contracts: Number(f.contracts), one_at_a_time: oneAtATime,
          daily_loss_usd: numOrNull(f.dailyLoss), daily_target_usd: numOrNull(f.dailyTarget), account_usd: Number(f.account),
          include_holdout: holdout, holdout_confirm: holdout ? confirm : null }));
        setMap(null);
      } else {
        const parse = (s: string) => s.split(",").map((x) => x.trim()).filter(Boolean).map((x) => (/^none$/i.test(x) ? null : Number(x)));
        setMap(await api.post("/api/lab/exit-map", { ...base(), stops_usd: parse(stops), targets_usd: parse(targets),
          time_stop_bars: Number(f.time), contracts: Number(f.contracts), one_at_a_time: oneAtATime }));
        setRun(null);
      }
    } catch (e: Json) { setErr(e.message); } finally { setBusy(null); }
  }
  const chosen = (hyps ?? []).find((h) => h.id === hid);

  return (
    <>
      <div className="page-head"><div><h1>Strategy Lab</h1>
        <div className="muted">Test any hypothesis — or your own rule — with stops and targets in dollars. Nothing is blocked; every run is recorded,
          and every result is checked against random-time entries, Monte Carlo, stress tests and the number of tries.</div></div>
        <div className="muted" style={{ fontSize: 12 }}>{meta ? `${meta.lab_trials} lab tests so far` : ""}</div></div>
      <div className="filters">
        {([["one", "One rule"], ["batch", "Test every hypothesis"]] as const).map(([k, l]) =>
          <button key={k} className={mode === k ? "primary" : ""} onClick={() => { const n = new URLSearchParams(sp); n.set("mode", k); setSp(n); }}>{l}</button>)}
      </div>
      {mode === "batch" ? <BatchPanel datasets={ds ?? []} /> : <>
      <Err e={err} />
      <div className="grid g2">
        <div className="card">
          <h2>1 · Rule</h2>
          <div className="filters">
            <input placeholder="search hypotheses…" value={filter} onChange={(e) => setFilter(e.target.value)} style={{ minWidth: 200 }} />
            <select value={hid} onChange={(e) => { const n = new URLSearchParams(sp); e.target.value ? n.set("hypothesis", e.target.value) : n.delete("hypothesis"); setSp(n); }} style={{ maxWidth: "100%" }}>
              <option value="">— choose a hypothesis —</option>
              {list.map((h) => <option key={h.id} value={h.id}>{h.title.slice(0, 110)}</option>)}
            </select>
          </div>
          {chosen && <div style={{ fontSize: 13, marginBottom: 6 }}><Link to={`/hypotheses/${chosen.id}`}>{chosen.title}</Link></div>}
          {hid && variants && (variants.length ? <div>
            <div className="muted" style={{ fontSize: 12, marginBottom: 4 }}>Versions you can run (nothing is blocked):</div>
            {variants.map((v) => <label key={v.key} style={{ display: "flex", gap: 8, alignItems: "flex-start", fontSize: 13, margin: "4px 0", flexDirection: "row", color: "var(--text-primary)" }}>
              <input type="radio" checked={variant === v.key || (variant === "auto" && v.key === variants[0].key)} onChange={() => setVariant(v.key)} />
              <span><b>{v.label}</b><br /><span className="muted mono" style={{ fontSize: 11.5 }}>{v.description}</span></span></label>)}
          </div> : <div className="notice">The engine cannot detect this hypothesis's conditions yet. Use the rule builder below to choose the events by hand.</div>)}
          <details style={{ marginTop: 10 }} open={useCustom}>
            <summary className="secondary">Rule builder (edit the rule itself)</summary>
            {(savedRules ?? []).length > 0 && <Field label="Load a saved rule"><select value={savedRule} onChange={(e) => {
              const selected = (savedRules ?? []).find((rule) => rule.id === e.target.value);
              setSavedRule(e.target.value);
              if (selected) { setSpecText(JSON.stringify(selected.spec, null, 2)); setUseCustom(true); }
            }}>
              <option value="">— Quantum Flow and other saved rules —</option>
              {(savedRules ?? []).map((rule) => <option key={rule.id} value={rule.id}>{rule.title}</option>)}
            </select></Field>}
            {savedRule && (() => {
              const selected = (savedRules ?? []).find((rule) => rule.id === savedRule);
              return selected ? <div className="muted" style={{ fontSize: 11.5, margin: "4px 0" }}>
                From: {selected.source}{selected.not_modelled ? ` · Not modelled: ${selected.not_modelled}` : ""}
              </div> : null;
            })()}
            <label style={{ flexDirection: "row", gap: 6, alignItems: "center", margin: "6px 0", color: "var(--text-primary)" }}>
              <input type="checkbox" checked={useCustom} onChange={(e) => setUseCustom(e.target.checked)} /> run this edited rule instead</label>
            {(() => {
              let cur = "close"; let ok = true;
              try { cur = JSON.parse(specText || "{}")?.entry?.timing ?? "close"; } catch { ok = false; }
              return <Field label="Entry timing" hint="when a break / sweep is checked: on the finished candle, or inside it (1-minute data)">
                <select value={cur} disabled={!ok || !specText} onChange={(e) => {
                  try { const s = JSON.parse(specText); s.entry = { ...(s.entry ?? { type: "next_open" }), timing: e.target.value };
                    setSpecText(JSON.stringify(s, null, 2)); setUseCustom(true); } catch { /* invalid JSON: leave it */ }
                }}>
                  <option value="close">wait for the candle close (enter next open)</option>
                  <option value="last_5m">enter in the last 5 minutes (15m: at minute 10)</option>
                  <option value="last_2m">enter in the last 2 minutes</option>
                </select></Field>;
            })()}
            <textarea value={specText} onChange={(e) => setSpecText(e.target.value)} rows={12} className="mono" style={{ width: "100%", fontSize: 12 }}
              placeholder='{"direction": "long", "anchor": {"event": "sweep", "params": {"side": "SELL_SIDE"}}, "steps": [], "entry": {"type": "next_open"}, "horizon_bars": 48}' />
            {meta && <div className="muted" style={{ fontSize: 11.5 }}>events: {meta.builder.events.join(", ")} · entries: {meta.builder.entries.join(", ")} · filters: {meta.builder.filters.join(", ")}.
              Stops and targets here are ignored: the lab uses your dollar exit.</div>}
          </details>
        </div>
        <div className="card">
          <h2>2 · Money and exits</h2>
          <div className="filters">
            <Field label="Data"><select value={dataset || longData?.id || ""} onChange={(e) => setDataset(e.target.value)}>
              {(ds ?? []).map((d) => <option key={d.id} value={d.id}>{d.symbol} {d.timeframe} · {d.rows.toLocaleString()} bars{d.storage === "lake" ? "" : " · old copy (clock-flagged)"}</option>)}</select></Field>
            <Field label="Contract"><select value={instrument} onChange={(e) => setInstrument(e.target.value)}>
              <option value="">default for the data</option>
              {(meta?.instruments ?? []).map((i: Json) => <option key={i.symbol} value={i.symbol}>{i.symbol} · ${i.usd_per_point}/pt · tick ${i.tick_value}</option>)}</select></Field>
          </div>
          <div className="filters">
            <Field label="Stop $ (per contract)"><input type="number" value={f.stop} onChange={set("stop")} style={{ width: 100 }} /></Field>
            <Field label="Target $ (blank = none)"><input type="number" value={f.target} onChange={set("target")} style={{ width: 100 }} /></Field>
            <Field label="Time stop (bars)"><input type="number" value={f.time} onChange={set("time")} style={{ width: 80 }} /></Field>
            <Field label="Contracts"><input type="number" value={f.contracts} onChange={set("contracts")} style={{ width: 70 }} /></Field>
          </div>
          <div className="filters">
            <Field label="Commission $/side" hint="per contract, incl. exchange fees (default $1.00 for MGC)"><input type="number" placeholder="default" value={f.comm} onChange={set("comm")} style={{ width: 90 }} /></Field>
            <Field label="Slippage in (ticks)"><input type="number" placeholder="1" value={f.slipIn} onChange={set("slipIn")} style={{ width: 80 }} /></Field>
            <Field label="Slippage out (ticks)" hint="stops and time exits; targets are limit orders"><input type="number" placeholder="1" value={f.slipOut} onChange={set("slipOut")} style={{ width: 80 }} /></Field>
            <Field label="Account $"><input type="number" value={f.account} onChange={set("account")} style={{ width: 90 }} /></Field>
          </div>
          <div className="filters">
            <Field label="Daily loss limit $"><input type="number" placeholder="none" value={f.dailyLoss} onChange={set("dailyLoss")} style={{ width: 100 }} /></Field>
            <Field label="Daily profit stop $"><input type="number" placeholder="none" value={f.dailyTarget} onChange={set("dailyTarget")} style={{ width: 100 }} /></Field>
            <label style={{ flexDirection: "row", gap: 6, alignItems: "center", color: "var(--text-primary)" }}>
              <input type="checkbox" checked={oneAtATime} onChange={(e) => setOneAtATime(e.target.checked)} /> one position at a time</label>
          </div>
          {stated?.available && <div className="notice" style={{ borderColor: "var(--accent)" }}>
            The source states an exit: <i>{stated.texts.filter(Boolean).join(" · ")}</i> → stop <b>{money(stated.stop_usd)}</b>
            {stated.target_usd ? <> · target <b>{money(stated.target_usd)}</b></> : null} per {stated.instrument} contract.
            {stated.notes.map((n: string) => <div key={n} className="muted" style={{ fontSize: 12 }}>{n}</div>)}
            <div><button onClick={() => setF({ ...f, stop: stated.stop_usd, target: stated.target_usd ?? "" })}>Use the source's exit</button></div>
          </div>}
          {stated?.unused_values?.length > 0 && <div className="muted" style={{ fontSize: 12 }}>Stated by the source but not executable yet: {stated.unused_values.join(", ")}</div>}
          <div className="filters">
            <button className="primary" disabled={!!busy || (!hid && !useCustom)} onClick={() => go("run")}>{busy === "run" ? "Running…" : "Run backtest"}</button>
          </div>
          <details style={{ marginBottom: 8 }}>
            <summary className="secondary">Exit map: try many dollar stops × targets at once</summary>
            <div className="filters" style={{ marginTop: 6 }}>
              <Field label="Stops $"><input value={stops} onChange={(e) => setStops(e.target.value)} style={{ width: 220 }} /></Field>
              <Field label="Targets $ (none = no target)"><input value={targets} onChange={(e) => setTargets(e.target.value)} style={{ width: 220 }} /></Field>
              <button disabled={!!busy || (!hid && !useCustom)} onClick={() => go("map")}>{busy === "map" ? "Mapping…" : "Run exit map"}</button>
            </div>
            <div className="muted" style={{ fontSize: 12 }}>Each cell counts as one try. The map reports how likely the best cell is a fluke and what re-picking the best exit every year would have earned.</div>
          </details>
          <details>
            <summary className="secondary">Protected holdout (July 2023 →)</summary>
            <div className="muted" style={{ fontSize: 12, margin: "6px 0" }}>These years are kept unseen so a finished rule can be judged once on data that never shaped it.
              Opening is allowed — it is your choice — but it is recorded and every later run of this rule will say so.</div>
            <div className="filters">
              <label style={{ flexDirection: "row", gap: 6, alignItems: "center", color: "var(--text-primary)" }}>
                <input type="checkbox" checked={holdout} onChange={(e) => setHoldout(e.target.checked)} /> include the holdout in this run</label>
              {holdout && <input placeholder={`type ${meta?.holdout_confirm ?? "OPEN HOLDOUT"}`} value={confirm} onChange={(e) => setConfirm(e.target.value)} />}
            </div>
          </details>
        </div>
      </div>
      {busy && <div className="muted">Working… the first run on a large dataset builds the signal cache (up to a minute on 5m data).</div>}
      {(hid || useCustom) && <AcrossMarkets base={base} />}
      {(hid || useCustom) && <ExitLabPanel base={base} />}
      {(hid || useCustom) && <ImprovePanel base={base} exit={() => ({ stop_usd: Number(f.stop), target_usd: String(f.target) === "" ? null : Number(f.target), time_stop_bars: Number(f.time), contracts: Number(f.contracts) })} />}
      {run && <RunResult r={run} />}
      {map && <MapResult m={map} />}
      </>}
    </>
  );
}
