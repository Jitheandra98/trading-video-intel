"""STATION Pine playbooks translated to Strategy Lab builder rules.

The rules preserve only conditions the deterministic OHLC engine can test.  The
source and `not_modelled` notes in index.json keep every omitted Station gate explicit.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path


def bias(direction: str) -> dict:
    return {"feature": "htf_trend", "op": "eq", "value": "bullish" if direction == "long" else "bearish",
            "params": {"tf": "1h", "ema": 50}}


def session(value: list[str]) -> dict:
    return {"feature": "session", "op": "in", "value": value}


RULES = [
    ("station01_appointment", "STATION Appointment A: order-block turn", "THE_STATION_APPOINTMENT_AUDITED, STATION2_QF_MERGED, STATION3_EVIDENCE",
     {"anchor": {"event": "ob_created", "params": {}}, "steps": [{"event": "choch", "params": {}, "within_bars": 16}],
      "filters": ["bias", "licensed"], "entry": {"type": "next_open"}},
     "Station's route-clear, named-destination and station-quality gates are not modelled."),
    ("station02_sweep_turn", "STATION sweep-and-turn appointment", "THE_STATION_v7_QF_STYLE ★ BUY/SELL; STATION ENGINE v3",
     {"anchor": {"event": "sweep", "params": {}}, "steps": [{"event": "choch", "params": {}, "within_bars": 8}],
      "filters": ["bias", "licensed"], "entry": {"type": "next_open"}},
     "The source requires the turn at a named supply/demand station; the builder tests the sweep and structure turn."),
    ("station03_breaker", "STATION breaker: door two retest", "STATION2_QF_MERGED / STATION3_EVIDENCE BREAKER door-2",
     {"anchor": {"event": "breaker_created", "params": {}}, "steps": [], "filters": ["bias", "licensed"],
      "entry": {"type": "fvg_first_touch", "within_bars": 24}},
     "The original target is a named route destination, not a fixed R target."),
    ("station04_london_bos", "STATION London continuation: BOS leaves FVG", "THE_STATION_v7_QF_STYLE London second-entry; STATION DELIVERY v4",
     {"anchor": {"event": "bos", "params": {}}, "steps": [{"event": "fvg_created", "params": {}, "within_bars": 3}],
      "filters": ["bias", "london"], "entry": {"type": "fvg_first_touch", "within_bars": 24}},
     "The source has a second-entry/freshness count and station route gate that are not modelled."),
    ("station05_first_touch", "STATION First Touch: order block rejection", "Station_FirstTouch_Research_v1; STATION2 reaction profile",
     {"anchor": {"event": "ob_created", "params": {}}, "steps": [], "filters": ["bias", "licensed"],
      "entry": {"type": "fvg_first_touch", "within_bars": 32}},
     "The Station reaction profile uses an ATR race and zone eligibility score; use this as its structural approximation."),
]


def build() -> None:
    directory = Path(__file__).parent
    index: list[dict] = []
    for key, title, source, template, missing in RULES:
        for direction in ("long", "short"):
            spec = copy.deepcopy(template)
            for step in [spec["anchor"], *spec["steps"]]:
                if step["event"] == "sweep":
                    step["params"]["side"] = "SELL_SIDE" if direction == "long" else "BUY_SIDE"
                else:
                    step["params"]["direction"] = "bullish" if direction == "long" else "bearish"
            spec["filters"] = [bias(direction) if item == "bias" else session(["london", "ny_am"]) if item == "licensed" else session(["london"]) for item in spec["filters"]]
            spec = {"direction": direction, **spec, "horizon_bars": 32, "entry_tf": "15m"}
            filename = f"{key}_{'buy' if direction == 'long' else 'sell'}.json"
            (directory / filename).write_text(json.dumps(spec, indent=2) + "\n")
            index.append({"file": filename, "title": f"{title} — {'BUY' if direction == 'long' else 'SELL (mirror)'}",
                          "from": source, "not_modelled": missing})
    (directory / "index.json").write_text(json.dumps(index, indent=2) + "\n")


if __name__ == "__main__":
    build()
