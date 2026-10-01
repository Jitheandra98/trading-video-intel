"""Vision heuristics (synthetic frames), OCR parsing, ingestion safety."""
import cv2
import numpy as np
import pytest

from tvie.ocr.base import OCRItem
from tvie.ocr.parse import classify_item, parse_price
from tvie.video.ingest import IngestError, ingest_video, sanitize_filename
from tvie.vision.screen import analyze_screen, calibrate_axis


def _axis_items(prices, x=1150, y0=100, dy=60):
    return [OCRItem(f"{p:,.3f}", (x, int(y0 + i * dy - 8), x + 70, int(y0 + i * dy + 8)), 0.98) for i, p in enumerate(prices)]


def test_calibration_recovers_linear_axis_and_rejects_outlier():
    items = _axis_items([2352, 2348, 2344, 2340, 2336, 2332])
    items.append(OCRItem("20", (1150, 400, 1170, 416), 0.99))  # e.g. a lot-size label in the axis column
    cal = calibrate_axis(items)
    assert cal is not None and cal.r2 > 0.9999 and cal.n_points == 6
    assert cal.price_at(100) == pytest.approx(2352, abs=0.01)
    assert cal.price_at(160) == pytest.approx(2348, abs=0.01)


def test_calibration_requires_price_increasing_upward():
    items = _axis_items([2332, 2336, 2340, 2344])  # inverted axis -> not a price axis
    assert calibrate_axis(items) is None


def _synthetic_chart():
    img = np.full((720, 1280, 3), (34, 23, 19), np.uint8)
    rng = np.random.default_rng(0)
    p = 400
    for i in range(60):
        x = 80 + i * 17
        o, c = p, p + rng.integers(-25, 26)
        col = (154, 166, 38) if c < o else (80, 83, 239)  # BGR teal (up on screen) / red
        cv2.line(img, (x, min(o, c) - 10), (x, max(o, c) + 10), col, 1)
        cv2.rectangle(img, (x - 5, min(o, c)), (x + 5, max(o, c) + 2), col, -1)
        p = int(np.clip(c, 150, 600))
    return img


def test_chart_frame_classified_as_chart_with_bbox():
    items = _axis_items([2360, 2355, 2350, 2345, 2340, 2335, 2330, 2325, 2320], x=1140, y0=80, dy=70)
    s = analyze_screen(_synthetic_chart(), items)
    assert s.is_chart and s.confidence <= 0.95
    assert s.chart_bbox is not None and s.chart_bbox[2] <= 1140
    assert s.panes and s.panes[0].calibration.confidence > 0.5


def test_text_slide_is_not_chart():
    img = np.full((720, 1280, 3), 245, np.uint8)
    items = [OCRItem("Lesson 3: Market Structure basics", (80, 100, 900, 150), 0.97),
             OCRItem("Always wait for confirmation", (80, 220, 800, 260), 0.97)]
    s = analyze_screen(img, items)
    assert not s.is_chart and s.label in ("text_slide", "slide", "unknown")


@pytest.mark.parametrize("text,field", [("4,673.899", "number"), ("09:30", "time_label"), ("XAUUSD", "symbol"),
                                        ("E 4658.820 · SL 4638.975 · tgt 4710.585", "trade_label"), ("FVG", "label")])
def test_ocr_field_classification(text, field):
    assert classify_item(OCRItem(text, (0, 0, 10, 10), 0.9)).field == field


def test_trade_label_values():
    v = classify_item(OCRItem("E4639.825·SL4619.706·tgt4710.585", (0, 0, 1, 1), 0.9)).value
    assert v == {"entry": 4639.825, "stop": 4619.706, "target": 4710.585}
    assert parse_price("4,673.899") == 4673.899 and parse_price("abc") is None


def test_sanitize_filename_blocks_traversal_and_shell_chars():
    assert sanitize_filename("../../etc/passwd") == "passwd"
    safe = sanitize_filename("my video; rm -rf ~.mp4")
    assert safe.endswith(".mp4") and not set(safe) & set(" ;~$`|&<>")
    assert "/" not in sanitize_filename("a/b\\c.mov")


def test_ingest_rejects_bad_extension_and_non_media(tmp_path):
    from tvie.db.session import SessionLocal

    bad = tmp_path / "evil.exe"
    bad.write_bytes(b"MZ....")
    fake = tmp_path / "fake.mp4"
    fake.write_text("not a video")
    with SessionLocal() as db:
        with pytest.raises(IngestError):
            ingest_video(db, bad)
        with pytest.raises(IngestError):
            ingest_video(db, fake)
