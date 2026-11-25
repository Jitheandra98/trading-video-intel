import { useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, fmtPct } from "../api";
import { FanChart, HeatTable, LineChart, SignedBars } from "../components/charts";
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
  ["Random-time twins, same exits", (_, p) => `${usd(p?.twins?.avg_trade_usd)} per trade${p?.placebo?.p != null ? ` · rule ${p.placebo.diff >= 0 ? "better" : "worse"} by ${money(Math.abs(p.placebo.diff), 2)} (p ${num(p.placebo.p)})` : ""}`],
  ["Win rate", (s) => fmtPct(s.win_rate, 0)],
  ["Profit factor", (s) => num(s.profit_factor)],
  ["Average win / loss", (s) => `${usd(s.avg_win_usd)} / ${usd(s.avg_loss_usd)}`],
  ["Max drawdown", (s) => money(s.max_drawdown_usd && -s.max_drawdown_usd)],
  ["Longest losing streak", (s) => `${s.longest_losing_streak ?? "—"} trades`],
  ["Worst day", (s) => usd0(s.worst_day_usd)],
  ["Sharpe (daily, yearly scale)", (s) => num(s.sharpe_daily_ann)],
  ["Costs paid", (s) => `${money(s.cost_usd)} (${money(s.avg_cost_usd, 2)} a trade, ${fmtPct(s.cost_share_of_stop, 0)} of the stop)`],
  ["Exits: target / stop / time", (s) => `${s.outcomes?.target ?? 0} / ${s.outcomes?.stop ?? 0} / ${s.outcomes?.time ?? 0}`],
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
        <h2>Results in dollars <span className="muted" style={{ fontWeight: 400, fontSize: 13 }}>· {r.exit.contracts} × {r.instrument.symbol} · stop {money(r.exit.stop_usd)} · target {r.exit.target_usd ? money(r.exit.target_usd) : "none"} · time stop {r.exit.time_stop_bars} bars</span></h2>
        <div className="muted" style={{ fontSize: 12, marginBottom: 6 }}>{r.rule.label} · {r.rule.description}</div>
        {r.holdout_note && <div className="notice">{r.holdout_note}</div>}
        <div className="table-wrap"><table>
          <thead><tr><th></th>{keys.map((k) => <th key={k} className="num">{r.periods[k].label}</th>)}</tr></thead>
          <tbody>{ROWS.map(([name, f]) => <tr key={name}><td className="secondary">{name}</td>
            {keys.map((k) => <td key={k} className="num">{r.periods[k].summary.n ? f(r.periods[k].summary, r.periods[k]) : "—"}</td>)}</tr>)}</tbody>
        </table></div>
      </div>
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
            <div>tests run in the lab</div><div>{sel.n_trials_used} <span className="muted">(this rule: {sel.rule_trials + 1})</span></div>
            <div>earlier variants (ledger)</div><div>~{sel.ledger_prior_trials.toLocaleString()} on the same gold history</div>
            <div>develop Sharpe is real</div><div>{fmtPct(dsr.psr, 0)} before counting tries · <b>{fmtPct(dsr.dsr, 0)}</b> after lab tries · {fmtPct(dsr.dsr_with_ledger, 0)} with the ledger</div>
            <div>days needed to prove it</div><div>{dsr.min_track_record_days == null || !isFinite(dsr.min_track_record_days) ? "never at this Sharpe" : `${Math.round(dsr.min_track_record_days).toLocaleString()} trading days`}</div>
            <div>holdout opened before</div><div>{sel.holdout_opened_before} time(s) for this rule</div>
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
        <div className="muted" style={{ fontSize: 12 }}>{m.rule.label} · {m.rule.description} · {m.signals} signals · {m.contracts} × {m.instrument.symbol}</div>
        <div className="filters" style={{ marginTop: 8 }}>{m.periods.map((p: Json) => <button key={p.key} className={per === p.key ? "primary" : ""} onClick={() => setPer(p.key)}>{p.label}</button>)}</div>
        <HeatTable rows={S} cols={T} value={(i, j) => cell(i, j)[per].avg_trade_usd} highlight={[bi, bj]}
          sub={(i, j) => { const c = cell(i, j)[per]; return `${c.n} tr · ${fmtPct(c.win_rate, 0)} · twin ${usd(c.twin_avg_trade_usd)}`; }}
          rowLabel={(v) => `$${v}`} colLabel={(v) => (v == null ? "no target" : `$${v}`)} fmt={(v) => usd(v)} />
        <div className="muted" style={{ fontSize: 12, marginTop: 6 }}>Blue = made money per trade, red = lost. "twin" = random-time entries with the same exit. The outlined cell was best on {m.periods[0].label}.</div>
      </div>
      <div className="grid g2">
        <div className="card"><h3>Overfitting checks ({o.n_cells} exits tried)</h3>
          <div className="kv">
            <div>Probability the best exit is a fluke (PBO)</div><div><b>{fmtPct(o.pbo?.pbo, 0)}</b> <span className="muted">over {o.pbo?.n_splits ?? 0} month splits</span></div>
            <div>Any exit better than no trading? (SPA)</div><div>p = <b>{num(o.spa_dev?.p_spa)}</b> <span className="muted">(Reality Check p = {num(o.spa_dev?.p_rc)})</span></div>
            <div>Best exit's develop Sharpe is real</div><div>{fmtPct(o.deflated_sharpe_best_dev?.dsr, 0)} after counting tries</div>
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

export default function Lab() {
  const [sp, setSp] = useSearchParams();
  const { data: meta } = useApi("/api/lab/meta");
  const { data: ds } = useApi<Json[]>("/api/datasets");
  const { data: hyps } = useApi<Json[]>("/api/hypotheses");
  const hid = sp.get("hypothesis") ?? "";
  const { data: variants } = useApi<Json[]>(hid ? `/api/lab/variants/${hid}` : null);
  const [filter, setFilter] = useState("");
  const [variant, setVariant] = useState("auto");
  const [useCustom, setUseCustom] = useState(false);
  const [specText, setSpecText] = useState("");
  const [dataset, setDataset] = useState("");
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

  const longData = (ds ?? []).find((d) => d.symbol === "XAUUSD" && d.timeframe === "15m" && d.rows > 100000) ?? (ds ?? [])[0];
  const list = useMemo(() => (hyps ?? []).filter((h) => !filter || h.title.toLowerCase().includes(filter.toLowerCase())).slice(0, 400), [hyps, filter]);
  useEffect(() => { setVariant("auto"); setRun(null); setMap(null); }, [hid]);
  useEffect(() => {
    const v = (variants ?? []).find((x) => x.key === variant) ?? (variants ?? [])[0];
    if (v) setSpecText(JSON.stringify(v.spec, null, 2));
  }, [variants, variant]);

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
            <label style={{ flexDirection: "row", gap: 6, alignItems: "center", margin: "6px 0", color: "var(--text-primary)" }}>
              <input type="checkbox" checked={useCustom} onChange={(e) => setUseCustom(e.target.checked)} /> run this edited rule instead</label>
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
              {(ds ?? []).map((d) => <option key={d.id} value={d.id}>{d.symbol} {d.timeframe} · {d.rows.toLocaleString()} bars</option>)}</select></Field>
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
      {run && <RunResult r={run} />}
      {map && <MapResult m={map} />}
    </>
  );
}
