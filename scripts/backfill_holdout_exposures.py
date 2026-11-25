"""One-off (2026-11-24, audit F15): classic hypothesis tests before this date read the protected holdout (2023-07 →)
on long datasets. Record each as a holdout exposure in the Strategy Lab registry so later runs warn about it."""
from sqlalchemy import select

from tvie.db.models import Backtest, LabRun, MarketDataset
from tvie.db.session import SessionLocal
from tvie.hypotheses.spec import HypothesisSpec
from tvie.lab.service import spec_hash

with SessionLocal() as db:
    done = {r.params.get("backtest_id") for r in db.scalars(select(LabRun).where(LabRun.kind == "legacy"))}
    n = 0
    for b in db.scalars(select(Backtest)):
        ds = db.get(MarketDataset, b.dataset_id)
        if b.id in done or ds is None or not (str(ds.start) < "2021-01-01" and str(ds.end) >= "2023-07-01"):
            continue
        try:
            h = spec_hash(HypothesisSpec.model_validate(b.spec))
        except Exception:  # noqa: BLE001
            h = "unparsed"
        db.add(LabRun(kind="legacy", hypothesis_id=b.hypothesis_id, rule_label="classic R test (read 2012–2026)", spec_hash=h,
                      spec=b.spec, dataset_id=b.dataset_id, instrument="MGC", params={"backtest_id": b.id},
                      n_variants=1, periods_read=["dev", "val", "holdout"], holdout_opened=True, dev_sharpe=None,
                      summary={"verdict": b.verdict}, created_at=b.created_at))
        n += 1
    db.commit()
    print("recorded", n, "holdout exposures")
