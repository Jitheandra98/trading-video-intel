"""Heuristic screen / chart understanding (classical CV + OCR geometry).

Outputs, per frame:

* ``label`` – tradingview | metatrader | other_chart | web_page | slide | text_slide | webcam | unknown
* ``is_chart`` + ``confidence`` – calibrated only loosely; scores are recorded so they can be
  re-fit against human labels later (see docs/VIDEO_PIPELINE.md)
* ``panes`` – one entry per detected price axis: chart bbox, axis bbox, y->price calibration
* ``regions`` – toolbars / sidebars / webcam overlay estimates

Nothing here is trained; it is deliberately transparent so failure modes are inspectable.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import cv2
import numpy as np

from tvie.ocr.base import OCRItem
from tvie.ocr.parse import PLATFORM_WORDS, WEB_WORDS, classify_item, parse_price

PROVIDER_NAME = "heuristic_v1"


@dataclass
class PriceCalibration:
    slope: float          # price per pixel (negative: price rises as y decreases)
    intercept: float
    n_points: int
    r2: float
    max_abs_resid: float
    confidence: float
    axis_x: float

    def price_at(self, y: float) -> float:
        return self.slope * y + self.intercept

    def y_at(self, price: float) -> float:
        return (price - self.intercept) / self.slope

    def to_json(self) -> dict:
        return {k: (round(v, 6) if isinstance(v, float) else v) for k, v in self.__dict__.items()}


@dataclass
class Pane:
    bbox: tuple[int, int, int, int]
    axis_bbox: tuple[int, int, int, int]
    calibration: PriceCalibration | None
    candle_components: int = 0

    def to_json(self) -> dict:
        return {"bbox": list(self.bbox), "axis_bbox": list(self.axis_bbox),
                "calibration": self.calibration.to_json() if self.calibration else None,
                "candle_components": self.candle_components}


@dataclass
class ScreenAnalysis:
    label: str
    is_chart: bool
    confidence: float
    chart_bbox: tuple[int, int, int, int] | None
    panes: list[Pane] = field(default_factory=list)
    regions: dict[str, Any] = field(default_factory=dict)
    scores: dict[str, Any] = field(default_factory=dict)
    ocr_fields: list[tuple[OCRItem, str | None, Any, float]] = field(default_factory=list)


# ------------------------------------------------------------------ candle detection


def candle_masks(img: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    h, s, v = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    sat = (s > 70) & (v > 90)
    bull = sat & (h >= 35) & (h <= 95)                      # green / teal
    bear = sat & ((h <= 8) | (h >= 165))                     # red
    return bull.astype(np.uint8), bear.astype(np.uint8)


def candle_components(mask: np.ndarray, min_area: int = 6) -> list[tuple[int, int, int, int]]:
    """Connected components shaped like candle bodies/wicks (thin, vertical-ish)."""
    n, _, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    out = []
    H, W = mask.shape
    for i in range(1, n):
        x, y, w, h, area = stats[i]
        if area < min_area or w > max(30, W * 0.02) or h < 4 or h > H * 0.6:
            continue
        fill = area / float(w * h)
        if h >= w * 1.2 and fill > 0.35:
            out.append((int(x), int(y), int(x + w), int(y + h)))
    return out


# ------------------------------------------------------------------ price axis calibration


def _robust_linfit(ys: np.ndarray, ps: np.ndarray) -> tuple[float, float, np.ndarray]:
    # Theil–Sen slope (robust to a few misread labels), then intercept by median
    slopes = []
    for i in range(len(ys)):
        for j in range(i + 1, len(ys)):
            if ys[j] != ys[i]:
                slopes.append((ps[j] - ps[i]) / (ys[j] - ys[i]))
    m = float(np.median(slopes)) if slopes else 0.0
    b = float(np.median(ps - m * ys))
    return m, b, ps - (m * ys + b)


def calibrate_axis(items: list[OCRItem]) -> PriceCalibration | None:
    pts = [(it.cy, parse_price(it.text), it) for it in items]
    pts = [(y, p, it) for y, p, it in pts if p is not None and p > 0]
    if len(pts) < 3:
        return None
    ys = np.array([p[0] for p in pts], dtype=float)
    ps = np.array([p[1] for p in pts], dtype=float)
    m, b, resid = _robust_linfit(ys, ps)
    if m >= 0:  # price must increase upward on screen
        return None
    scale = float(np.median(np.abs(np.diff(np.sort(ps))))) or 1.0
    keep = np.abs(resid) <= max(scale * 0.05, 1e-9) * 3
    if keep.sum() < 3:
        return None
    m, b, resid = _robust_linfit(ys[keep], ps[keep])
    if m >= 0:
        return None
    pred = m * ys[keep] + b
    ss_res = float(((ps[keep] - pred) ** 2).sum())
    ss_tot = float(((ps[keep] - ps[keep].mean()) ** 2).sum()) or 1e-9
    r2 = 1 - ss_res / ss_tot
    n = int(keep.sum())
    conf = max(0.0, min(1.0, (r2 - 0.99) / 0.01)) * min(1.0, n / 6)
    return PriceCalibration(slope=m, intercept=b, n_points=n, r2=round(r2, 6),
                            max_abs_resid=float(np.abs(resid).max()), confidence=round(conf, 3),
                            axis_x=float(np.median([it.cx for _, _, it in pts])))


def find_price_axes(items: list[OCRItem], width: int) -> list[list[OCRItem]]:
    """Cluster numeric OCR items into vertical columns (one per price axis)."""
    nums = [it for it in items if parse_price(it.text) is not None and ("." in it.text or "," in it.text)]
    if len(nums) < 3:
        return []
    nums.sort(key=lambda it: it.bbox[2])
    clusters: list[list[OCRItem]] = []
    tol = max(12.0, width * 0.012)
    for it in nums:  # cluster on right edge (axis labels are right/left aligned in a column)
        for c in clusters:
            if abs(np.median([x.bbox[2] for x in c]) - it.bbox[2]) <= tol or abs(np.median([x.bbox[0] for x in c]) - it.bbox[0]) <= tol:
                c.append(it)
                break
        else:
            clusters.append([it])
    axes = [c for c in clusters if len(c) >= 4 and len({round(x.cy / 5) for x in c}) >= 4]
    return sorted(axes, key=lambda c: np.median([x.cx for x in c]))


# ------------------------------------------------------------------ main entry


def analyze_screen(img: np.ndarray, ocr_items: list[OCRItem]) -> ScreenAnalysis:
    H, W = img.shape[:2]
    scores: dict[str, Any] = {}
    regions: dict[str, Any] = {}

    parsed = [(it, *_cls(it)) for it in ocr_items]
    ocr_text = " ".join(it.text for it in ocr_items).lower()

    bull, bear = candle_masks(img)
    bull_c, bear_c = candle_components(bull), candle_components(bear)
    scores["bull_components"], scores["bear_components"] = len(bull_c), len(bear_c)

    # platform cues
    plat_hits = {p: sum(1 for w in words if w in ocr_text) for p, words in PLATFORM_WORDS.items()}
    scores["platform_hits"] = plat_hits
    web_hits = sum(1 for w in WEB_WORDS if w in ocr_text)
    scores["web_hits"] = web_hits

    # price axes -> panes
    axes = find_price_axes(ocr_items, W)
    panes: list[Pane] = []
    left_edge = 0
    for ax in axes:
        cal = calibrate_axis(ax)
        ax_x0 = int(min(it.bbox[0] for it in ax))
        ax_x1 = int(max(it.bbox[2] for it in ax))
        y0 = int(min(it.bbox[1] for it in ax))
        y1 = int(max(it.bbox[3] for it in ax))
        # pane spans from previous axis (or left edge) to this axis; vertical extent from candles if available
        span = y1 - y0
        comps = [c for c in bull_c + bear_c
                 if left_edge <= c[0] < ax_x0 and c[1] >= y0 - 0.15 * span and c[3] <= y1 + 0.15 * span]
        if comps:
            cy0 = int(np.percentile([c[1] for c in comps], 1))
            cy1 = int(np.percentile([c[3] for c in comps], 99))
            cx0 = int(np.percentile([c[0] for c in comps], 1))
            y0, y1 = max(0, min(y0, cy0)), min(H, max(y1, cy1))
            x0 = max(left_edge, min(cx0, ax_x0 - 1))
        else:
            x0 = left_edge
        panes.append(Pane(bbox=(x0, y0, ax_x0, y1), axis_bbox=(ax_x0, y0, ax_x1, y1), calibration=cal,
                          candle_components=len(comps)))
        left_edge = ax_x1 + 1
    scores["price_axes"] = len(axes)
    scores["calibrated_axes"] = sum(1 for p in panes if p.calibration and p.calibration.confidence >= 0.5)

    # webcam / person: frontal face detector
    face_area = 0.0
    try:
        cascade = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        faces = cascade.detectMultiScale(gray, scaleFactor=1.2, minNeighbors=6, minSize=(max(40, W // 30),) * 2)
        if len(faces):
            fx, fy, fw, fh = max(faces, key=lambda f: f[2] * f[3])
            face_area = fw * fh / float(W * H)
            regions["webcam"] = [int(max(0, fx - fw)), int(max(0, fy - fh // 2)), int(min(W, fx + 2 * fw)), int(min(H, fy + 3 * fh))]
    except Exception:  # cascade unavailable -> just skip
        pass
    scores["face_area"] = round(face_area, 4)

    # text density (slides / web pages)
    words = [it for it in ocr_items if len(it.text) >= 4 and parse_price(it.text) is None]
    text_area = sum((it.bbox[2] - it.bbox[0]) * (it.bbox[3] - it.bbox[1]) for it in words) / float(W * H)
    scores["text_items"], scores["text_area"] = len(words), round(text_area, 4)
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    scores["gray_std"] = round(float(gray.std()), 2)

    # ---- chart evidence score (0..1), transparent additive model
    n_candles = len(bull_c) + len(bear_c)
    candle_ev = min(1.0, n_candles / 40.0) * (1.0 if (bull_c and bear_c) else 0.6)
    axis_ev = 1.0 if scores["calibrated_axes"] else (0.5 if axes else 0.0)
    chart_score = 0.55 * candle_ev + 0.45 * axis_ev
    scores["chart_score"] = round(chart_score, 3)

    if chart_score >= 0.45:
        is_chart = True
        if plat_hits["tradingview"] >= 1 and plat_hits["tradingview"] >= plat_hits["metatrader"]:
            label = "tradingview"
        elif plat_hits["metatrader"] >= 1:
            label = "metatrader"
        elif plat_hits["other_chart"] >= 1:
            label = "other_chart"
        else:
            label = "other_chart"
        conf = chart_score
        if label != "other_chart":
            conf = conf + 0.05
        conf = min(0.95, conf)  # heuristic: never claim certainty
    else:
        is_chart = False
        if face_area > 0.04:
            label, conf = "webcam", min(0.9, 0.5 + face_area * 3)
        elif web_hits >= 2:
            label, conf = "web_page", 0.5 + min(0.3, web_hits * 0.05)
        elif text_area > 0.04 and scores["gray_std"] < 70:
            label, conf = "text_slide", 0.5
        elif text_area > 0.02:
            label, conf = "slide", 0.4
        else:
            label, conf = "unknown", 0.3
        conf = round(conf * (1 - chart_score), 3)

    chart_bbox = None
    if panes:
        main = max(panes, key=lambda p: (p.bbox[2] - p.bbox[0]) * (p.bbox[3] - p.bbox[1]))
        chart_bbox = main.bbox
    elif is_chart and (bull_c or bear_c):
        cs = bull_c + bear_c
        chart_bbox = (int(np.percentile([c[0] for c in cs], 1)), int(np.percentile([c[1] for c in cs], 1)),
                      int(np.percentile([c[2] for c in cs], 99)), int(np.percentile([c[3] for c in cs], 99)))

    if chart_bbox:
        x0, y0, x1, y1 = chart_bbox
        if y0 > H * 0.03:
            regions["top_toolbar"] = [0, 0, W, int(min(y0, H * 0.12))]
        if panes and panes[0].bbox[0] > W * 0.02:
            regions["left_toolbar"] = [0, 0, int(panes[0].bbox[0]), H]
        right = max(p.axis_bbox[2] for p in panes) if panes else x1
        if W - right > W * 0.06:
            regions["right_sidebar"] = [int(right), 0, W, H]
        time_items = [it for it, f, _, _ in parsed if f == "time_label" and it.cy > y1 - 5]
        if time_items:
            regions["time_axis"] = [int(min(i.bbox[0] for i in time_items)), int(min(i.bbox[1] for i in time_items)),
                                    int(max(i.bbox[2] for i in time_items)), int(max(i.bbox[3] for i in time_items))]

    return ScreenAnalysis(label=label, is_chart=is_chart, confidence=round(float(conf), 3), chart_bbox=chart_bbox,
                          panes=panes, regions=regions, scores=scores, ocr_fields=parsed)


def _cls(it: OCRItem) -> tuple[str | None, Any, float]:
    p = classify_item(it)
    return p.field, p.value, p.parse_confidence
