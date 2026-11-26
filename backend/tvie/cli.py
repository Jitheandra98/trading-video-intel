"""Command-line interface.

  tvie migrate
  tvie ingest PATH [--symbol XAUUSD --timeframe 5m --creator X --title T --source S] [--process]
  tvie ingest-url URL [--limit 25 --symbol XAUUSD --timeframe 5m --max-height 1080] [--audio-only] [--delete-media] [--process]
  tvie upgrade-video VIDEO_ID       # pass 2: full chart analysis for a transcript-only video
  tvie process VIDEO_ID [--stages a,b,c]
  tvie videos
  tvie load-ohlcv CSV --symbol XAUUSD --timeframe 5m [--tz UTC] [--time-col ...]
  tvie datasets
  tvie hypotheses
  tvie test HYPOTHESIS_ID --dataset DATASET_ID [--sensitivity PATH=v1,v2,...] [--walk-forward PATH=v1,v2 --folds 4]
  tvie test-spec SPEC.json --dataset DATASET_ID
  tvie serve [--port 8000]
"""
from __future__ import annotations

import argparse
import json
import sys

from sqlalchemy import select

from tvie.db.session import SessionLocal, migrate
from tvie.log import configure_logging


def _p(obj) -> None:
    print(json.dumps(obj, indent=2, default=str))


def cmd_ingest(a) -> None:
    from tvie.video.ingest import ingest_video

    with SessionLocal() as db:
        r = ingest_video(db, a.path, source=a.source or a.path, creator=a.creator, title=a.title, symbol=a.symbol,
                         timeframe=a.timeframe)
        print(f"{'duplicate of' if r.duplicate else 'ingested'} {r.video.id}  {r.video.filename}  {r.video.duration_sec:.1f}s")
        vid = r.video.id
    if a.process:
        from tvie.pipeline.orchestrator import process_video

        print("status:", process_video(vid))


def cmd_ingest_url(a) -> None:
    from tvie.config import get_settings
    from tvie.pipeline.orchestrator import delete_media, process_video
    from tvie.video.youtube import ingest_url

    def after(video_id: str) -> str | None:
        if not a.process:
            return None
        st = process_video(video_id)
        freed = delete_media(video_id) if a.delete_media else 0  # delete_media refuses unless COMPLETED
        print(f"    processed {video_id}: {st}" + (f" (freed {freed / 1e6:.0f} MB)" if freed else ""), flush=True)
        return st

    with SessionLocal() as db:
        res = ingest_url(db, a.url, limit=a.limit, symbol=a.symbol, timeframe=a.timeframe,
                         max_height=a.max_height or get_settings().url_max_height, max_minutes=a.max_minutes,
                         audio_only=a.audio_only, skip_silent=not a.include_silent, after_ingest=after,
                         on_progress=lambda st, d: print(f"  {st}: {d}", flush=True))
    counts: dict[str, int] = {}
    for r in res:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
        print(f"{r['status']:10s} {r.get('video_id', ''):22s} {r.get('title') or r['url']}  {r.get('error') or r.get('reason') or ''}")
    print("summary:", counts)
    if counts.get("blocked"):
        print("STOPPED: YouTube is blocking downloads (bot check). Wait a few hours and re-run the same command to resume,"
              " or set TVIE_YTDLP_COOKIES_BROWSER=chrome to use your signed-in browser session.")


def cmd_upgrade(a) -> None:
    from tvie.pipeline.orchestrator import process_video
    from tvie.video.youtube import upgrade_to_video

    with SessionLocal() as db:
        v = upgrade_to_video(db, a.video_id)
    print("upgraded", v.id, v.width, "x", v.height)
    print("status:", process_video(v.id, ["frames", "vision", "context", "events", "sequences", "claims", "setups", "hypotheses"]))


def cmd_reextract(a) -> None:
    """Re-run the cheap knowledge stages over every stored transcript (after ontology / extractor changes)."""
    from tvie.db.models import Video
    from tvie.pipeline.orchestrator import VideoPipeline

    stages = ["concepts", "context", "events", "sequences", "claims", "setups"]
    with SessionLocal() as db:
        ids = [v.id for v in db.scalars(select(Video).where(Video.status.in_(["COMPLETED", "PARTIAL"])))]
    for i, vid in enumerate(ids, 1):
        VideoPipeline(vid, stages=stages).run()
        print(f"[{i}/{len(ids)}] {vid}", flush=True)
    VideoPipeline(ids[-1], stages=["hypotheses"]).run() if ids else None
    print("re-extracted", len(ids), "videos")


def cmd_process(a) -> None:
    from tvie.pipeline.orchestrator import process_video

    print("status:", process_video(a.video_id, a.stages.split(",") if a.stages else None))


def cmd_videos(a) -> None:
    from tvie.db.models import Video

    with SessionLocal() as db:
        for v in db.scalars(select(Video).order_by(Video.imported_at)):
            print(f"{v.id}  {v.status:10s} {v.filename:40s} {v.duration_sec or 0:7.1f}s  {v.symbol or (v.meta or {}).get('inferred', {}).get('symbol') or '-'}")


def cmd_load_ohlcv(a) -> None:
    from tvie.market.store import import_ohlcv

    with SessionLocal() as db:
        ds, created = import_ohlcv(db, a.path, symbol=a.symbol, timeframe=a.timeframe, source_tz=a.tz,
                                   time_col=a.time_col, fmt=a.format)
        print(f"{'imported' if created else 'already present'} {ds.id}: {ds.symbol} {ds.timeframe} rows={ds.rows} "
              f"{ds.start} -> {ds.end} quality={ds.quality}")


def cmd_fetch_data(a) -> None:
    """Download free market data and import it as datasets (one per timeframe)."""
    from tvie.market.sources import fetch_histdata, fetch_yahoo, resample_ohlcv
    from tvie.market.store import import_dataframe

    tfs = [t.strip() for t in a.timeframes.split(",") if t.strip()]
    with SessionLocal() as db:
        if a.source == "histdata":
            df = fetch_histdata(a.symbol, a.start_year, a.end_year,
                                on_progress=lambda label, n: print(f"  {label}: {n:,} 1m bars", flush=True))
            fails = df.attrs.get("failures", [])
            if fails:
                print("  not available:", [f[0] for f in fails])
            src = f"histdata.com {a.symbol} M1 {df.index[0]:%Y-%m-%d}..{df.index[-1]:%Y-%m-%d} (NY local w/ DST -> UTC)"
            for tf in tfs:
                bars = df if tf == "1m" else resample_ohlcv(df, tf)
                ds, created = import_dataframe(db, bars, symbol=a.as_symbol or a.symbol, timeframe=tf, source=src,
                                               source_tz="America/New_York")
                print(f"{'imported' if created else 'exists  '} {ds.id} {ds.symbol} {tf} rows={ds.rows:,} {ds.start:%Y-%m-%d}..{ds.end:%Y-%m-%d}", flush=True)
        else:
            for tf in tfs:
                df = fetch_yahoo(a.symbol, tf)
                ds, created = import_dataframe(db, df, symbol=a.as_symbol or a.symbol.replace("=F", ""), timeframe=tf,
                                               source=f"yahoo {a.symbol} {tf} (continuous futures)")
                print(f"{'imported' if created else 'exists  '} {ds.id} {ds.symbol} {tf} rows={ds.rows:,} {ds.start:%Y-%m-%d}..{ds.end:%Y-%m-%d}", flush=True)


def cmd_study001(a) -> None:
    import json as _json

    from tvie.research import study001 as S

    if a.stage == "screen":
        df, fs = S.load()
        res = S.screen(df, fs)
        dev_ok, val_ok, fin = S.select(res)
        print(f"candidates tested: {len(res)}  pass DEVELOP: {len(dev_ok)}  pass VALIDATE: {len(val_ok)}  "
              f"FDR<10% on DEVELOP: {int((res.dev_q < 0.10).sum())}")
        dev_ok.to_csv(S.OUT / "pass_develop.csv", index=False)
        val_ok.to_csv(S.OUT / "pass_validate.csv", index=False)
        if len(fin):
            print("frozen finalists ->", S.freeze_finalists(fin))
            print(fin[["key", "dev_n", "dev_exp", "dev_ci_low", "val_n", "val_exp"]].to_string(index=False))
        else:
            print("no candidate passed both DEVELOP and VALIDATE - nothing to take to HOLDOUT")
    elif a.stage == "ml":
        print(_json.dumps(S.ml_stage(), indent=2, default=str)[:6000])
    elif a.stage == "holdout":
        for r in S.holdout():
            c = r["cost_0.35"]
            print(f"{'CONFIRMED' if r['confirmed'] else 'not confirmed':14s} {r['key']:55s} n={c['n']} exp={c['exp']} "
                  f"CI=[{c['ci_low']},{c['ci_high']}] baseline={c.get('baseline_exp')} cost0.2={r['cost_0.2']['exp']} "
                  f"cost0.6={r['cost_0.6']['exp']}")


def cmd_study002(a) -> None:
    import json as _json

    from tvie.research import study002 as S

    if a.stage == "screen":
        res = S.screen()
        dev_ok, val_ok, fin = S.select_finalists(res)
        dev_ok.to_csv(S.OUT / "pass_develop.csv", index=False)
        val_ok.to_csv(S.OUT / "pass_validate.csv", index=False)
        print(f"tests: {len(res)}  by component/tf: {res.groupby(['component', 'tf']).size().to_dict()}")
        print(f"pass DEVELOP: {len(dev_ok)}  pass VALIDATE: {len(val_ok)}  DEVELOP FDR<10%: {int((res.dev_q < 0.10).sum())}")
        if len(fin):
            print(fin[["tf", "key", "dev_n", "dev_exp", "dev_ci_low", "val_n", "val_exp"]].to_string(index=False))
        else:
            print("no candidate passed DEVELOP and VALIDATE")
    elif a.stage == "confirm":
        out = S.confirm()
        for k, v in out.items():
            if k.startswith("B"):
                print(f"{k:28s} OOS {v['oos']}  confirmed={v['confirmed']}")
            else:
                print(f"{k:28s} independent {v['independent_2012_2023H1']}  holdout {v['holdout_2023H2_2026']}  confirmed={v['confirmed']}")
    elif a.stage == "holdout":
        for r in S.holdout():
            c = r["cost_0.25"]
            print(f"{'FORWARD-TEST CANDIDATE' if r['forward_test_candidate'] else 'not confirmed':22s} {r['tf']:4s} {r['key'][:60]:60s} "
                  f"n={c['n']} exp={c['exp']} CI=[{c['ci_low']},{c['ci_high']}] q={r['bh_q']}")


def cmd_study003(a) -> None:
    from tvie.research import study003 as S

    if a.stage == "screen":
        res = S.screen()
        fin = S.select_finalists(res)
        print(f"variants: {len(res)}  DEVELOP FDR<10%: {int((res.dev_q < 0.10).sum())}")
        cols = ["signal", "k", "R", "loss", "target", "dev_trades", "dev_mean_day", "dev_ci_low", "val_trades", "val_mean_day"]
        print(res.groupby("signal")[["dev_mean_day", "val_mean_day"]].agg(["mean", "max"]).round(2).to_string())
        print(fin[cols].to_string(index=False) if len(fin) else "no variant passed DEVELOP and VALIDATE")
    elif a.stage == "holdout":
        for r in S.holdout():
            h = r[f"sig_cost_{S.COST}"]
            print(f"{'PAPER-TRADING CANDIDATE' if r['paper_trading_candidate'] else 'not confirmed':24s} {r['signal']} k={r['k']} R={r['R']} "
                  f"loss={r['loss']} target={r['target']}  $/day={h['mean_day']} CI=[{h['ci_low']},{h['ci_high']}] "
                  f"random={r[f'random_cost_{S.COST}']['mean_day']} p_half={h['ruin']['p_half']}")


def cmd_study004(a) -> None:
    from tvie.research import study004 as S

    if a.stage == "screen":
        res = S.screen()
        fin = S.select_finalists(res)
        print(f"variants: {len(res)}  DEVELOP FDR<10%: {int((res.dev_q < 0.10).sum())}")
        cols = ["tf", "zone_tf", "entry", "R", "trend", "dev_n", "dev_exp", "dev_ci_low", "dev_base", "val_n", "val_exp", "val_base"]
        print(res.sort_values("dev_exp", ascending=False)[cols].head(12).to_string(index=False))
        print(fin[cols].to_string(index=False) if len(fin) else "no variant passed DEVELOP and VALIDATE")
    else:
        for r in S.holdout():
            s = r["sig_cost_0.25"]
            print(f"{'PAPER-TRADING CANDIDATE' if r['paper_trading_candidate'] else 'not confirmed':24s} {r['tf']} {r['zone_tf']} {r['entry']} R{r['R']} {r['trend']} "
                  f"n={s['n']} exp={s['exp']} CI=[{s['ci_low']},{s['ci_high']}] @0.40={r['sig_cost_0.4']['exp']} random={r['random_cost_0.25']['exp']}")


def cmd_ingest_web(a) -> None:
    from tvie.web import ingest as W

    stored: list[str] = []

    def prog(u, res):
        print(f"{res.status:16s} {res.mentions:4d}  {u}", flush=True)
        if res.status == "stored":
            stored.append(res.video_id)

    if a.what == "sites":
        sites = [s for s in W.SITES if not a.site or s.host == a.site]
        _p(W.crawl_sites(sites, a.max_pages, a.min_mentions, prog))
    elif a.what == "books":
        from tvie.web import books as B

        _p(B.ingest_books(progress=prog))
    elif a.what == "local-books":
        from pathlib import Path as _P

        from tvie.web import books as B

        _p(B.ingest_local(_P(a.urls[0]), progress=prog))
    elif a.what == "arxiv":
        _p(W.arxiv(a.max_pages or 100, progress=prog))
    else:
        with W.client() as c:
            pol = W.Polite(c)
            for u in a.urls:
                prog(u, W.fetch_page(pol, u, min_mentions=a.min_mentions))
    if not a.no_process:
        from sqlalchemy import select as _sel

        from tvie.db.models import Video
        from tvie.db.session import SessionLocal

        with SessionLocal() as db:   # every unprocessed web/paper document, including earlier --no-process runs
            todo = [v.id for v in db.scalars(_sel(Video).where(Video.status == "QUEUED", Video.has_audio.is_(False)))
                    if (v.meta or {}).get("kind") in ("web", "paper", "book")]
        print(f"processing {len(todo)} documents ...", flush=True)
        res = W.process_documents(todo)
        print({k: sum(1 for v in res.values() if v == k) for k in set(res.values())})


def cmd_study005(a) -> None:
    from tvie.research import study005 as S

    if a.stage == "screen":
        res = S.screen()
        dev_ok, val_ok, fin = S.select_finalists(res)
        dev_ok.to_csv(S.OUT / "pass_develop.csv", index=False)
        val_ok.to_csv(S.OUT / "pass_validate.csv", index=False)
        print(f"tests: {len(res)}  by class/tf: {res.groupby(['cls', 'tf']).size().to_dict()}")
        print(f"pass DEVELOP: {len(dev_ok)}  pass VALIDATE: {len(val_ok)}  DEVELOP FDR<10%: {int((res.dev_q < 0.10).sum())}")
        print(fin[["tf", "cls", "desc", "dev_n", "dev_exp", "dev_ci_low", "val_n", "val_exp"]].to_string(index=False)
              if len(fin) else "no rule passed DEVELOP and VALIDATE")
    else:
        for r in S.holdout():
            c = r["cost_0.25"]
            print(f"{'FORWARD-TEST CANDIDATE' if r['forward_test_candidate'] else 'not confirmed':22s} {r['tf']:4s} {r['desc'][:90]} "
                  f"n={c['n']} exp={c['exp']} CI=[{c['ci_low']},{c['ci_high']}] q={r['bh_q']} @0.40={r['cost_0.4']['exp']}")


def cmd_study006(a) -> None:
    from tvie.research import study006 as S

    if a.stage == "screen":
        res = S.screen()
        fin = S.select_finalists(res)
        cols = ["key", "dev_n", "dev_exp", "dev_ci_low", "dev_base_exp", "dev_win", "dev_usd_per_day", "val_n", "val_exp", "val_base_exp"]
        print(res[cols].to_string(index=False))
        print("to HOLDOUT:", fin.key.tolist())
    else:
        for r in S.holdout():
            h = r["cost_0.4"]
            print(f"{'PAPER-TRADING CANDIDATE' if r['paper_trading_candidate'] else 'not confirmed':24s} {r['key']:16s} n={h['n']} "
                  f"R={h['exp']} CI=[{h['ci_low']},{h['ci_high']}] $/trade={h['usd_per_trade']} $/day={h['usd_per_day']} "
                  f"random R={r['random_cost_0.4']['exp']} p_half={h['ruin'].get('p_half')} q={r['bh_q']}")


def cmd_study012(a) -> None:
    import json as _json

    from tvie.research import study012 as S

    if a.stage == "screen":
        for tf in a.tf.split(","):
            S.screen(tf)
    else:
        print(_json.dumps(S.report(), indent=2, default=float))


def cmd_market(a) -> None:
    from tvie.market import universe as U

    if a.action == "status":
        for r in U.status():
            print(f"{r['symbol']:9s} {r['asset_class']:7s} {r['source']:12s} {r['instrument']:7s} "
                  f"{'in lake (' + r['base'] + ', ' + str(r['mb']) + ' MB)' if r['in_lake'] else '-'}")
        return
    symbols = list(U.UNIVERSE) if a.symbols == ["all"] else [x.upper() for x in a.symbols]
    if a.action == "import-gold":
        print(U.import_existing_xauusd())
        return
    for sym in symbols:
        if sym == "XAUUSD":
            continue                     # gold comes from the zips we already have: tvie market import-gold
        try:
            r = U.ingest(sym, start_year=a.start_year, rebuild=a.rebuild,
                         on_progress=lambda s_, y, n: print(f"  {s_} {y}: {n:,} bars", flush=True))
            print(r, flush=True)
        except Exception as exc:  # noqa: BLE001 - one market failing must not stop the rest
            print(f"{sym}: FAILED {exc!r}"[:300], flush=True)


def cmd_datasets(a) -> None:
    from tvie.db.models import MarketDataset

    with SessionLocal() as db:
        for d in db.scalars(select(MarketDataset)):
            print(f"{d.id}  {d.symbol:8s} {d.timeframe:4s} rows={d.rows:7d}  {d.start} -> {d.end}  {d.source}")


def cmd_hypotheses(a) -> None:
    from tvie.db.models import Hypothesis

    with SessionLocal() as db:
        for h in db.scalars(select(Hypothesis).order_by(Hypothesis.created_at)):
            print(f"{h.id}  {h.status:15s} n_videos={h.video_sample_count}  {h.title}")


def _parse_grid(s: str | None):
    if not s:
        return None, None
    path, vals = s.split("=", 1)
    return path, [json.loads(v) for v in vals.split(",")]


def cmd_test(a) -> None:
    from tvie.backtest.service import run_hypothesis_test

    sens = _parse_grid(a.sensitivity)
    wf = _parse_grid(a.walk_forward)
    with SessionLocal() as db:
        bt = run_hypothesis_test(db, a.hypothesis_id, a.dataset, sensitivity=sens if sens[0] else None,
                                 walk_forward=wf if wf[0] else None, folds=a.folds, spec_overrides=None)
        _p({"backtest_id": bt.id, "verdict": bt.verdict, "summary": bt.results.get("summary"),
            "flags": bt.robustness.get("flags")})


def cmd_test_spec(a) -> None:
    from tvie.backtest.service import run_spec_test
    from tvie.hypotheses.spec import HypothesisSpec

    spec = HypothesisSpec.model_validate(json.load(open(a.spec)))
    with SessionLocal() as db:
        bt = run_spec_test(db, spec, a.dataset)
        _p({"backtest_id": bt.id, "verdict": bt.verdict, "summary": bt.results.get("summary")})


def cmd_serve(a) -> None:
    import uvicorn

    uvicorn.run("tvie.api.main:app", host=a.host, port=a.port, reload=False)


def main(argv: list[str] | None = None) -> None:
    configure_logging()
    ap = argparse.ArgumentParser(prog="tvie")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("migrate")
    p = sub.add_parser("ingest"); p.add_argument("path"); p.add_argument("--symbol"); p.add_argument("--timeframe")
    p.add_argument("--creator"); p.add_argument("--title"); p.add_argument("--source"); p.add_argument("--process", action="store_true")
    p = sub.add_parser("ingest-url"); p.add_argument("url"); p.add_argument("--limit", type=int, default=25)
    p.add_argument("--symbol"); p.add_argument("--timeframe"); p.add_argument("--max-height", type=int)
    p.add_argument("--max-minutes", type=float, default=None)
    p.add_argument("--audio-only", action="store_true", help="transcript pass: download audio only, skip chart analysis")
    p.add_argument("--delete-media", action="store_true", help="delete downloaded media after processing")
    p.add_argument("--include-silent", action="store_true", help="also ingest videos titled 'silent'")
    p.add_argument("--process", action="store_true")
    p = sub.add_parser("upgrade-video", help="download full video for an audio-only record and run chart analysis")
    p.add_argument("video_id")
    sub.add_parser("reextract", help="re-run concepts/events/claims/setups/hypotheses over stored transcripts")
    p = sub.add_parser("process"); p.add_argument("video_id"); p.add_argument("--stages")
    sub.add_parser("videos")
    p = sub.add_parser("load-ohlcv"); p.add_argument("path"); p.add_argument("--symbol", required=True)
    p.add_argument("--timeframe", required=True); p.add_argument("--tz", default="UTC"); p.add_argument("--time-col")
    p.add_argument("--format", choices=["auto", "csv", "json"], default="auto")
    p = sub.add_parser("fetch-data", help="download free market data (histdata | yahoo) and import it")
    p.add_argument("source", choices=["histdata", "yahoo"]); p.add_argument("symbol")
    p.add_argument("--start-year", type=int, default=2015); p.add_argument("--end-year", type=int)
    p.add_argument("--timeframes", default="5m,15m,1h"); p.add_argument("--as-symbol")
    p = sub.add_parser("study001", help="pre-registered ICT sweep model study (docs/studies/STUDY_001_PROTOCOL.md)")
    p.add_argument("stage", choices=["screen", "holdout", "ml"])
    p = sub.add_parser("study002", help="pre-registered Study 002 (docs/studies/STUDY_002_PROTOCOL.md)")
    p.add_argument("stage", choices=["screen", "confirm", "holdout"])
    p = sub.add_parser("study003", help="pre-registered Study 003 scalper (docs/studies/STUDY_003_PROTOCOL.md)")
    p.add_argument("stage", choices=["screen", "holdout"])
    p = sub.add_parser("study005", help="pre-registered Study 005: every extracted rule (docs/studies/STUDY_005_PROTOCOL.md)")
    p.add_argument("stage", choices=["screen", "holdout"])
    p = sub.add_parser("study006", help="pre-registered Study 006: owner's key-level sweep model")
    p.add_argument("stage", choices=["screen", "holdout"])
    p = sub.add_parser("study012", help="pre-registered Study 012: random stop/take-profit (docs/studies/STUDY_012_PROTOCOL.md)")
    p.add_argument("stage", choices=["screen", "report"]); p.add_argument("--tf", default="1h,15m,5m")
    p = sub.add_parser("market", help="multi-market data lake: status | ingest SYMBOL… | ingest all | import-gold")
    p.add_argument("action", choices=["status", "ingest", "import-gold"]); p.add_argument("symbols", nargs="*", default=["all"])
    p.add_argument("--start-year", type=int, default=2012)
    p.add_argument("--rebuild", action="store_true", help="replace the lake file instead of merging (after a source fix)")
    p = sub.add_parser("ingest-web", help="ingest public trading web pages / arXiv abstracts (robots.txt obeyed)")
    p.add_argument("what", choices=["sites", "arxiv", "urls", "books", "local-books"]); p.add_argument("urls", nargs="*")
    p.add_argument("--site"); p.add_argument("--max-pages", type=int); p.add_argument("--min-mentions", type=int, default=5)
    p.add_argument("--no-process", action="store_true")
    p = sub.add_parser("study004", help="pre-registered Study 004 trade-through zones (docs/studies/STUDY_004_PROTOCOL.md)")
    p.add_argument("stage", choices=["screen", "holdout"])
    sub.add_parser("datasets")
    sub.add_parser("hypotheses")
    p = sub.add_parser("test"); p.add_argument("hypothesis_id"); p.add_argument("--dataset", required=True)
    p.add_argument("--sensitivity"); p.add_argument("--walk-forward"); p.add_argument("--folds", type=int, default=4)
    p = sub.add_parser("test-spec"); p.add_argument("spec"); p.add_argument("--dataset", required=True)
    p = sub.add_parser("serve"); p.add_argument("--port", type=int, default=8000); p.add_argument("--host", default="127.0.0.1")
    a = ap.parse_args(argv)
    if a.cmd == "migrate":
        migrate()
        print("database at head")
        return
    migrate()
    {"ingest": cmd_ingest, "ingest-url": cmd_ingest_url, "upgrade-video": cmd_upgrade, "reextract": cmd_reextract, "process": cmd_process, "videos": cmd_videos, "load-ohlcv": cmd_load_ohlcv,
     "datasets": cmd_datasets, "fetch-data": cmd_fetch_data, "study001": cmd_study001, "study002": cmd_study002, "study003": cmd_study003, "study004": cmd_study004, "study005": cmd_study005, "study012": cmd_study012, "market": cmd_market, "study006": cmd_study006, "ingest-web": cmd_ingest_web, "hypotheses": cmd_hypotheses, "test": cmd_test, "test-spec": cmd_test_spec,
     "serve": cmd_serve}[a.cmd](a)


if __name__ == "__main__":
    main(sys.argv[1:])
