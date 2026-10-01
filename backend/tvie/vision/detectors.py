"""Visual object detectors (pluggable).

Each detector implements ``VisualDetector.detect(img, ctx) -> list[DetectionOut]``.
The v1 detectors are classical CV; a learned detector (YOLO / RT-DETR) can be registered
under the same interface without touching the pipeline (see ``register_detector``).

Detections are *visual evidence*: a green box is a green box. Mapping it to a concept
("possible FVG / demand zone") happens downstream, with its own confidence.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Protocol

import cv2
import numpy as np

from tvie.ocr.parse import classify_item, parse_price
from tvie.vision.screen import Pane, ScreenAnalysis


@dataclass
class DetectionOut:
    kind: str
    bbox: tuple[int, int, int, int]
    confidence: float
    attributes: dict[str, Any] = field(default_factory=dict)


@dataclass
class DetectContext:
    screen: ScreenAnalysis


class VisualDetector(Protocol):
    name: str

    def detect(self, img: np.ndarray, ctx: DetectContext) -> list[DetectionOut]: ...


_REGISTRY: dict[str, Callable[[], VisualDetector]] = {}


def register_detector(name: str, factory: Callable[[], VisualDetector]) -> None:
    _REGISTRY[name] = factory


def all_detectors() -> list[VisualDetector]:
    return [f() for f in _REGISTRY.values()]


def _pane_for(screen: ScreenAnalysis, x: float) -> Pane | None:
    for p in screen.panes:
        if p.bbox[0] <= x <= p.axis_bbox[2]:
            return p
    return None


def _price_range(p: Pane | None, y0: float, y1: float) -> dict:
    if not p or not p.calibration or p.calibration.confidence < 0.5:
        return {}
    a, b = p.calibration.price_at(y0), p.calibration.price_at(y1)
    return {"price_top": round(max(a, b), 4), "price_bottom": round(min(a, b), 4),
            "price_calibration_conf": p.calibration.confidence}


def _color_class(hsv_mean: np.ndarray) -> str:
    h, s, _ = hsv_mean
    if s < 40:
        return "gray"
    if 35 <= h <= 95:
        return "green"
    if h <= 10 or h >= 160:
        return "red"
    if 95 < h <= 135:
        return "blue"
    if 10 < h < 35:
        return "orange"
    return "purple"


class ZoneBoxDetector:
    """Filled, semi-transparent rectangles inside chart panes (FVG / OB / supply-demand boxes)."""

    name = "zone_box_cv_v1"

    def detect(self, img: np.ndarray, ctx: DetectContext) -> list[DetectionOut]:
        out: list[DetectionOut] = []
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        for pane in ctx.screen.panes:
            x0, y0, x1, y1 = pane.bbox
            if x1 - x0 < 50 or y1 - y0 < 50:
                continue
            sub = hsv[y0:y1, x0:x1]
            # tinted fills: moderate saturation, not near-black
            mask = ((sub[..., 1] > 35) & (sub[..., 2] > 35)).astype(np.uint8)
            mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (25, 3)))
            mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (9, 5)))
            contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            pw = x1 - x0
            for c in contours:
                bx, by, bw, bh = cv2.boundingRect(c)
                if bw < pw * 0.06 or bh < 4 or bh > (y1 - y0) * 0.6:
                    continue
                rect = cv2.contourArea(c) / float(bw * bh)
                if rect < 0.75:
                    continue
                region = sub[by:by + bh, bx:bx + bw].reshape(-1, 3)
                color = _color_class(region.mean(axis=0))
                gx0, gy0 = x0 + bx, y0 + by
                attrs = {"color": color, "width_frac": round(bw / pw, 3), "rectangularity": round(rect, 3),
                         **_price_range(pane, gy0, gy0 + bh)}
                conf = round(min(0.9, 0.4 + 0.5 * rect * min(1.0, bw / (pw * 0.2))), 3)
                out.append(DetectionOut("zone_box", (gx0, gy0, gx0 + bw, gy0 + bh), conf, attrs))
        return out


class HorizontalLineDetector:
    """Long thin horizontal lines (levels, PDH/PDL lines, drawn S/R)."""

    name = "hline_cv_v1"

    def detect(self, img: np.ndarray, ctx: DetectContext) -> list[DetectionOut]:
        out: list[DetectionOut] = []
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        for pane in ctx.screen.panes:
            x0, y0, x1, y1 = pane.bbox
            pw = x1 - x0
            if pw < 80 or y1 - y0 < 50:
                continue
            sub = gray[y0:y1, x0:x1]
            bg = np.median(sub)
            diff = (np.abs(sub.astype(np.int16) - int(bg)) > 30).astype(np.uint8)
            k = max(40, int(pw * 0.25))
            lines = cv2.morphologyEx(diff, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (k, 1)))
            rows = np.where(lines.sum(axis=1) > k)[0]
            if not len(rows):
                continue
            groups = np.split(rows, np.where(np.diff(rows) > 2)[0] + 1)
            for g in groups:
                if len(g) > 4:  # thick bands are boxes, not lines
                    continue
                yy = int(g.mean())
                xs = np.where(lines[g[0]] > 0)[0]
                lx0, lx1 = int(xs.min()), int(xs.max())
                attrs = {"length_frac": round((lx1 - lx0) / pw, 3), "dashed_or_solid": "unknown"}
                pr = _price_range(pane, y0 + yy, y0 + yy)
                if pr:
                    attrs["price"] = pr["price_top"]
                    attrs["price_calibration_conf"] = pr["price_calibration_conf"]
                out.append(DetectionOut("horizontal_line", (x0 + lx0, y0 + yy - 1, x0 + lx1, y0 + yy + 1),
                                        round(min(0.85, 0.5 + 0.4 * (lx1 - lx0) / pw), 3), attrs))
        return out


class PositionToolDetector:
    """TradingView long/short position tool: a green box and a red box stacked vertically.

    long  -> green (target) above red (stop); short -> red above green.
    Entry = shared boundary. Mapped to prices when the pane is calibrated.
    """

    name = "position_tool_cv_v1"

    def detect(self, img: np.ndarray, ctx: DetectContext) -> list[DetectionOut]:
        boxes = ZoneBoxDetector().detect(img, ctx)
        greens = [b for b in boxes if b.attributes.get("color") == "green"]
        reds = [b for b in boxes if b.attributes.get("color") == "red"]
        out = []
        for g in greens:
            for r in reds:
                gx0, gy0, gx1, gy1 = g.bbox
                rx0, ry0, rx1, ry1 = r.bbox
                overlap = max(0, min(gx1, rx1) - max(gx0, rx0)) / float(max(1, max(gx1 - gx0, rx1 - rx0)))
                if overlap < 0.8:
                    continue
                if abs(gy1 - ry0) <= 4:
                    direction, entry_y, tgt_y, stop_y = "LONG", (gy1 + ry0) / 2, gy0, ry1
                elif abs(ry1 - gy0) <= 4:
                    direction, entry_y, tgt_y, stop_y = "SHORT", (ry1 + gy0) / 2, gy1, ry0
                else:
                    continue
                attrs: dict[str, Any] = {"direction": direction,
                                         "rr_pixels": round(abs(tgt_y - entry_y) / max(1.0, abs(entry_y - stop_y)), 2)}
                pane = _pane_for(ctx.screen, (gx0 + gx1) / 2)
                if pane and pane.calibration and pane.calibration.confidence >= 0.5:
                    cal = pane.calibration
                    attrs.update(entry=round(cal.price_at(entry_y), 4), target=round(cal.price_at(tgt_y), 4),
                                 stop=round(cal.price_at(stop_y), 4), price_calibration_conf=cal.confidence)
                bbox = (min(gx0, rx0), min(gy0, ry0), max(gx1, rx1), max(gy1, ry1))
                out.append(DetectionOut("position_tool", bbox, round(0.5 * overlap + 0.2, 3), attrs))
        return out


class TextAnnotationDetector:
    """OCR text inside chart panes that is not an axis label (drawing labels, trade tags)."""

    name = "text_annotation_ocr_v1"

    def detect(self, img: np.ndarray, ctx: DetectContext) -> list[DetectionOut]:
        out = []
        for it, fld, val, pconf in ctx.screen.ocr_fields:
            pane = _pane_for(ctx.screen, it.cx)
            if not pane or not (pane.bbox[0] <= it.cx < pane.axis_bbox[0] and pane.bbox[1] <= it.cy <= pane.bbox[3]):
                continue
            if fld in ("number", "time_label") or parse_price(it.text) is not None:
                continue
            attrs: dict[str, Any] = {"text": it.text, "ocr_confidence": it.confidence, "field": fld}
            kind = "text_annotation"
            if fld == "trade_label":
                kind = "trade_label"
                attrs["trade"] = val
            elif fld == "label":
                attrs["concepts"] = val
            out.append(DetectionOut(kind, it.bbox, round(it.confidence * max(pconf, 0.5), 3), attrs))
        return out


class CandleClusterDetector:
    """Aggregate candle evidence per pane (count + colours). Per-candle OHLC extraction from
    pixels is a planned detector (see docs/ROADMAP.md) and is NOT implemented here."""

    name = "candle_cluster_cv_v1"

    def detect(self, img: np.ndarray, ctx: DetectContext) -> list[DetectionOut]:
        s = ctx.screen.scores
        out = []
        for pane in ctx.screen.panes:
            if pane.candle_components >= 10:
                out.append(DetectionOut("candle_cluster", pane.bbox, round(min(0.9, pane.candle_components / 60), 3),
                                        {"components": pane.candle_components}))
        if not out and ctx.screen.is_chart and ctx.screen.chart_bbox:
            n = s.get("bull_components", 0) + s.get("bear_components", 0)
            out.append(DetectionOut("candle_cluster", ctx.screen.chart_bbox, round(min(0.9, n / 60), 3),
                                    {"components": n, "bull": s.get("bull_components"), "bear": s.get("bear_components")}))
        return out


register_detector("zone_box", ZoneBoxDetector)
register_detector("horizontal_line", HorizontalLineDetector)
register_detector("position_tool", PositionToolDetector)
register_detector("text_annotation", TextAnnotationDetector)
register_detector("candle_cluster", CandleClusterDetector)

__all__ = ["DetectionOut", "DetectContext", "VisualDetector", "register_detector", "all_detectors", "classify_item"]
