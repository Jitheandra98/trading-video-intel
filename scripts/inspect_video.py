"""Print everything extracted for one video (debug helper)."""
import json
import sqlite3
import sys

c = sqlite3.connect("data/tvie.db"); c.row_factory = sqlite3.Row
v = sys.argv[1]
J = lambda s: json.loads(s) if s else None
print("--- frames")
for r in c.execute("select f.timestamp_sec t, f.reason_selected rs, fc.label, fc.is_chart, fc.confidence, fc.price_calibration pc from frames f left join frame_classifications fc on fc.frame_id=f.id where f.video_id=? order by t", (v,)):
    pc = J(r["pc"]) or {}
    print(f"{r['t']:6.1f} {r['label'] or '-':12s} chart={r['is_chart']} conf={r['confidence']} cal_r2={pc.get('r2')} n={pc.get('n_points')} {r['rs']}")
print("--- detections", [tuple(r) for r in c.execute("select kind,count(*) from detections d join frames f on f.id=d.frame_id where f.video_id=? group by kind", (v,))])
print("--- events")
for r in c.execute("select * from events where video_id=? order by timestamp_sec", (v,)):
    vo = J(r["visual_observation"]) or {}
    print(f"{r['timestamp_sec']:6.1f} {r['type']:16s} {r['direction'] or '-':10s} conf={r['confidence']:.2f} tf={r['timeframe']} sess={r['session']} src={r['sources']} ocr={vo.get('ocr_label_match')} screen={vo.get('screen')}")
print("--- sequences")
for r in c.execute("select * from sequences where video_id=?", (v,)):
    print(r["signature"], r["timings"])
print("--- claims")
for r in c.execute("select * from claims where video_id=?", (v,)):
    print(r["claim_type"], r["confidence"], repr(r["quote"]))
print("--- hypotheses")
for r in c.execute("select * from hypotheses"):
    print(r["id"], r["status"], r["video_sample_count"], r["title"], "| unop:", r["unoperationalized"], "| notes:", r["notes"])
