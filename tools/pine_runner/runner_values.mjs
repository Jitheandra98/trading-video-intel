// Run one owner Pine script unchanged on XAUUSD history and dump its buy/sell signals as JSON.
// usage: node runner.mjs <script.pine> <chartTF minutes> <startISO> <endISO> <out.json>
import { PineTS, Indicator } from 'pinets';
import fs from 'fs';

process.on('SIGINT', () => process.exit(130));
const [, , scriptPath, chartTfArg, startIso, endIso, outPath] = process.argv;
const buf = fs.readFileSync(new URL('./xau5m.f64', import.meta.url));
const A = new Float64Array(buf.buffer, buf.byteOffset, buf.byteLength / 8);
const N = A.length / 5;
if (A[0] < 1e11) for (let i = 0; i < N; i++) A[i * 5] *= 1000;   // seconds -> ms

function tfMinutes(tf) {
  const s = String(tf).trim().toUpperCase();
  if (s === '' ) return Number(chartTfArg);
  let m;
  if ((m = s.match(/^(\d+)$/))) return Number(m[1]);
  if ((m = s.match(/^(\d+)M$/)) && !s.endsWith('MO')) return Number(m[1]);
  if ((m = s.match(/^(\d+)H$/))) return Number(m[1]) * 60;
  if ((m = s.match(/^(\d*)D$/))) return (Number(m[1]) || 1) * 1440;
  if ((m = s.match(/^(\d*)W$/))) return (Number(m[1]) || 1) * 10080;
  if ((m = s.match(/^(\d*)(MO|M)$/))) return (Number(m[1]) || 1) * 43200;
  if ((m = s.match(/^(\d+)S$/))) return Math.max(1, Number(m[1]) / 60);
  return Number(chartTfArg);
}

let DXY = null;
function loadArr(file) {
  const b = fs.readFileSync(new URL(file, import.meta.url));
  const X = new Float64Array(b.buffer, b.byteOffset, b.byteLength / 8);
  const n = X.length / 5;
  if (X[0] < 1e11) for (let i = 0; i < n; i++) X[i * 5] *= 1000;
  return X;
}
const cache = new Map();
function lowerBound(X, n, t) { let lo = 0, hi = n; while (lo < hi) { const m = (lo + hi) >> 1; if (X[m * 5] < t) lo = m + 1; else hi = m; } return lo; }
function bars(tfMin, sDate, eDate, sym = 'XAU') {
  const key = sym + ':' + tfMin + ':' + (sDate || 0) + ':' + (eDate || 0);
  const A_ = sym === 'DXY' ? (DXY ||= loadArr('./dxy5m.f64')) : A;
  const N_ = A_.length / 5;
  if (!cache.has(key)) {
    const out = [];
    const ms = tfMin * 60000;
    let cur = null;
    const i0 = sDate ? lowerBound(A_, N_, sDate - 8 * 86400000) : 0;
    const i1 = eDate ? lowerBound(A_, N_, eDate) : N_;
    for (let i = i0; i < i1; i++) {
      const t = A_[i * 5];
      let b;
      if (tfMin >= 10080) { const d = new Date(t); const day = (d.getUTCDay() + 6) % 7; b = Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate() - day); }
      else if (tfMin >= 1440) { b = Math.floor(t / 86400000) * 86400000; }
      else b = Math.floor(t / ms) * ms;
      if (!cur || cur.openTime !== b) {
        if (cur) out.push(cur);
        cur = { openTime: b, open: A_[i * 5 + 1], high: A_[i * 5 + 2], low: A_[i * 5 + 3], close: A_[i * 5 + 4], volume: 1 };
      } else {
        cur.high = Math.max(cur.high, A_[i * 5 + 2]); cur.low = Math.min(cur.low, A_[i * 5 + 3]); cur.close = A_[i * 5 + 4]; cur.volume += 1;
      }
    }
    if (cur) out.push(cur);
    const span = tfMin >= 10080 ? 7 * 86400000 : tfMin >= 1440 ? 86400000 : ms;
    for (const k of out) {
      k.closeTime = k.openTime + span; k.quoteAssetVolume = 0; k.numberOfTrades = 0;
      k.takerBuyBaseAssetVolume = 0; k.takerBuyQuoteAssetVolume = 0; k.ignore = 0;
    }
    cache.set(key, out);
  }
  const all = cache.get(key);
  return all.filter(k => (!sDate || k.openTime >= sDate) && (!eDate || k.openTime < eDate));
}

const provider = {
  configure() {},
  async getMarketData(tickerId, timeframe, limit, sDate, eDate) {
    // higher timeframes get extra warm-up history before the window
    const tfm = tfMinutes(timeframe);
    const W = process.env.PINE_HTF_WARM_DAYS ? Number(process.env.PINE_HTF_WARM_DAYS) : null;
    const warm = W !== null ? (tfm > Number(chartTfArg) ? W * 86400000 : 0)
                            : (tfm >= 1440 ? 400 * 86400000 : tfm >= 60 ? 120 * 86400000 : 0);
    const tk = String(tickerId || '').toUpperCase();
    const sym = /DXY/.test(tk) ? 'DXY' : (tk === '' || /XAU|GOLD|GC|MGC/.test(tk)) ? 'XAU' : null;
    if (sym === 'DXY' && !fs.existsSync(new URL('./dxy5m.f64', import.meta.url))) return [];
    if (sym === null) return [];                       // no data for other markets -> na (never gold in disguise)
    return bars(tfm, sDate ? sDate - warm : sDate, eDate, sym);
  },
  async getSymbolInfo() {
    return { current_contract: '', description: 'Gold / U.S. Dollar', isin: '', main_tickerid: 'OANDA:XAUUSD', prefix: 'OANDA',
      root: 'XAUUSD', ticker: 'XAUUSD', tickerid: 'OANDA:XAUUSD', type: 'commodity', basecurrency: 'XAU', country: '',
      currency: 'USD', timezone: 'Etc/UTC', employees: 0, industry: '', sector: '', shareholders: 0,
      shares_outstanding_float: 0, shares_outstanding_total: 0, expiration_date: 0, session: '24x7', volumetype: 'base',
      mincontract: 1, minmove: 1, mintick: 0.01, pointvalue: 1, pricescale: 100, recommendations_buy: 0,
      recommendations_buy_strong: 0, recommendations_date: 0, recommendations_hold: 0, recommendations_sell: 0,
      recommendations_sell_strong: 0, recommendations_total: 0, target_price_average: 0, target_price_date: 0,
      target_price_estimates: 0, target_price_high: 0, target_price_low: 0, target_price_median: 0 };
  },
};


// Replace input.*(defval, ...) / input(defval, ...) calls with their default value (tests always use defaults).
// PineTS re-parses every input call on every bar, which dominates run time for scripts with hundreds of inputs.
function inlineInputs(code) {
  const re = /\binput(?:\.(?:int|float|bool|string|session|timeframe|source|color|symbol|price|text_area|time))?\s*\(/g;
  let out = '', last = 0, m, n = 0;
  while ((m = re.exec(code)) !== null) {
    const start = m.index, open = re.lastIndex - 1;
    let depth = 0, i = open, str = null, argEnd = -1, args = [], argStart = open + 1;
    for (; i < code.length; i++) {
      const ch = code[i];
      if (str) { if (ch === '\\') { i++; continue; } if (ch === str) str = null; continue; }
      if (ch === '"' || ch === "'") { str = ch; continue; }
      if (ch === '(' || ch === '[') depth++;
      else if (ch === ')' || ch === ']') { depth--; if (depth === 0) { args.push(code.slice(argStart, i)); break; } }
      else if (ch === ',' && depth === 1) { args.push(code.slice(argStart, i)); argStart = i + 1; }
    }
    if (i >= code.length) break;
    let def = null;
    for (const a of args) { const k = a.match(/^\s*defval\s*=\s*([\s\S]*)$/); if (k) { def = k[1]; break; } }
    if (def === null && args.length && !/^\s*\w+\s*=/.test(args[0])) def = args[0];
    if (def === null) continue;
    out += code.slice(last, start) + '(' + def.trim() + ')';
    last = i + 1; re.lastIndex = i + 1; n++;
  }
  return [out + code.slice(last), n];
}

const LONG = /\b(buy|long|bull|bullish|bul)\b|▲|🟢|\bB\b/i;
const SHORT = /\b(sell|short|bear|bearish)\b|▼|🔴|\bS\b/i;
const NOT_ENTRY = /(exit|close|\btp\d?\b|take.?profit|target|\bsl\b|stop|pre[- ]?signal|\bpre\b|warn|hit|invalid|cancel|cooldown|radar|approach|watch|setup forming|zone only|journal|ghost|background|candle colou?r)/i;

const t0 = Date.now();
const out = { script: scriptPath, chart_tf: Number(chartTfArg), start: startIso, end: endIso, status: 'ok', error: null,
  titles: {}, long: [], short: [], strategy_trades: [], ms: 0 };
try {
  // Compatibility rewrites (same meaning on TradingView; PineTS rejects the original form). Logged in out.patches.
  let src = fs.readFileSync(scriptPath, 'utf8');
  const patches = [];
  const rw = (re, to, name) => { const n = (src.match(re) || []).length; if (n) { src = src.replace(re, to); patches.push(`${name} x${n}`); } };
  rw(/max_labels_count\s*=\s*\d+/g, 'max_labels_count = 100000', 'keep all labels');
  rw(/time\(\s*timeframe\.period\s*,\s*"(?:America|Europe|Asia|Etc|UTC|GMT)[^"]*"\s*\)/g, 'time', 'time(tf, timezone)->time');
  rw(/(\d{4})-2400/g, '$1-0000', 'session 2400->0000');
  rw(/request\.security\(\s*([^,()]+(?:\([^()]*\))?)\s*,\s*""\s*,/g, 'request.security($1, timeframe.period,', 'security "" -> chart tf');
  if (process.env.PINE_NO_INLINE !== '1') { const [c2, k] = inlineInputs(src); if (k) { src = c2; patches.push(`inline inputs x${k}`); } }
  out.patches = patches;
  const isStrategy = /^\s*strategy\s*\(/m.test(src);
  // PineTS fills strategy() orders only in candle-array mode; indicators use the provider (multi-timeframe support)
  const pt = isStrategy
    ? new PineTS(bars(tfMinutes(chartTfArg), Date.parse(startIso), Date.parse(endIso)).map(k => ({ ...k })))
    : new PineTS(provider, 'XAUUSD', String(chartTfArg), undefined, Date.parse(startIso), Date.parse(endIso));
  out.mode = isStrategy ? 'candles' : 'provider';
  const ind = new Indicator(src);
  for (const k of ['max_labels_count', 'max_lines_count', 'max_boxes_count']) {
    try { ind.prop[k] = 100000; } catch (e) { patches.push(`prop ${k} not settable: ${String(e.message || e).slice(0, 60)}`); }
  }
  const res = await pt.run(ind);
  out.values = {};
  for (const [title, p] of Object.entries(res.plots || {})) {
    if (!title.startsWith('v_')) continue;
    out.values[title] = (p.data || []).filter(x => x && typeof x.value === 'number' && Number.isFinite(x.value)).map(x => [x.time, x.value]);
  }
  const plots = res.plots || {};
  const L = new Set(), S = new Set();
  for (const [title, p] of Object.entries(plots)) {
    if (title.startsWith('__')) continue;
    const d = p.data || [];
    const shape = d.find(x => x && x.options && (x.options.shape || x.options.char || x.options.location));
    if (!shape) continue;                                      // only plotshape / plotchar series are signals
    const isL = LONG.test(title) && !SHORT.test(title), isS = SHORT.test(title) && !LONG.test(title);
    const role = NOT_ENTRY.test(title) ? 'ignored (exit/info)' : isL ? 'LONG' : isS ? 'SHORT' : 'ignored (no side)';
    const hits = d.filter(x => x && x.value !== null && x.value !== undefined && x.value !== false && !(typeof x.value === 'number' && Number.isNaN(x.value)));
    out.titles[title] = { role, n: hits.length };
    if (role === 'LONG') hits.forEach(x => L.add(x.time));
    if (role === 'SHORT') hits.forEach(x => S.add(x.time));
  }
  // labels with BUY / SELL text (scripts that mark entries with label.new); final snapshot incl. deleted ones
  const md = res.marketData || [];
  const labels = (plots['__labels__'] && plots['__labels__'].data) || [];
  let nl = 0, ns = 0;
  const EXITLBL = /(journal|stop|delivered|\btime\b|exit|close|\btp\d?\b|hit|✔|✖|✘|invalid|cancel|radar|\bR\s*$)/i;
  for (const x of labels) {
    const items = Array.isArray(x.value) ? x.value : [x.value];
    for (const lb of items) {
      if (!lb || typeof lb !== 'object') continue;
      const first = String(lb.text ?? '').split('\n')[0];
      if (!first || EXITLBL.test(first)) continue;
      const isL = /\b(BUY|LONG)\b/i.test(first), isS = /\b(SELL|SHORT)\b/i.test(first);
      if (isL === isS) continue;
      let tm = null;
      if (lb.xloc === 'bt') tm = lb.x;
      else if (Number.isFinite(lb.x) && md[lb.x]) tm = md[lb.x].openTime;
      if (tm == null) continue;
      if (isL) { L.add(tm); nl++; } else { S.add(tm); ns++; }
      (out.label_signals ||= []).push({ t: tm, dir: isL ? 1 : -1, tag: first.replace(/[^A-Za-z0-9 ()★\-]/g, '').trim().slice(0, 40) });
    }
  }
  if (nl || ns) out.titles['__labels BUY/SELL__'] = { role: 'LONG/SHORT', n: nl + ns };
  // strategy() fills: with process_orders_on_close the fill happens at the SIGNAL bar's close (entry_time = signal bar);
  // otherwise at the next bar's open (signal bar = entry_time - one chart bar). Used only when the script draws no
  // entry markers of its own, so a strategy can never add an earlier (look-ahead) timestamp to drawn signals.
  const st = res.strategy;
  const tfms = Number(chartTfArg) * 60000;
  const onClose = /process_orders_on_close\s*=\s*true/.test(src);
  let nst = 0;
  if (L.size === 0 && S.size === 0) {
    for (const tr of [...((st && st.closedtrades) || []), ...((st && st.opentrades) || [])]) {
      if (!tr || !Number.isFinite(tr.entry_time) || !tr.size) continue;
      (tr.size > 0 ? L : S).add(onClose ? tr.entry_time : tr.entry_time - tfms);
      nst++;
    }
  }
  if (nst) out.titles['__strategy entries__'] = { role: 'LONG/SHORT', n: nst, fill: onClose ? 'on close' : 'next open' };
  out.long = [...L].sort((a, b) => a - b);
  out.short = [...S].sort((a, b) => a - b);
} catch (e) {
  out.status = 'error';
  out.error = String(e && e.message ? e.message : e).slice(0, 300);
}
out.ms = Date.now() - t0;
fs.writeFileSync(outPath, JSON.stringify(out));
console.log(JSON.stringify({ script: scriptPath.split('/').pop(), status: out.status, error: out.error, long: out.long.length, short: out.short.length, ms: out.ms, titles: out.titles }).slice(0, 900));
process.exit(0);
