"""OCR provider interface. OCR output is *evidence with confidence*, never ground truth."""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Protocol

from tvie.config import Settings, get_settings


@dataclass
class OCRItem:
    text: str
    bbox: tuple[int, int, int, int]  # x0, y0, x1, y1
    confidence: float

    @property
    def cx(self) -> float:
        return (self.bbox[0] + self.bbox[2]) / 2

    @property
    def cy(self) -> float:
        return (self.bbox[1] + self.bbox[3]) / 2

    def to_json(self) -> dict:
        return {"text": self.text, "bbox": list(self.bbox), "confidence": self.confidence}


class OCRProvider(Protocol):
    name: str

    def read(self, image_path: Path) -> list[OCRItem]: ...


class NoOCR:
    name = "none"

    def read(self, image_path: Path) -> list[OCRItem]:
        return []


class RapidOCRProvider:
    """PaddleOCR models via ONNX runtime (no system Tesseract needed)."""

    name = "rapidocr"

    def __init__(self) -> None:
        from rapidocr_onnxruntime import RapidOCR

        self._engine = RapidOCR()

    def read(self, image_path: Path) -> list[OCRItem]:
        result, _ = self._engine(str(image_path))
        items: list[OCRItem] = []
        for box, text, score in result or []:
            xs = [p[0] for p in box]
            ys = [p[1] for p in box]
            items.append(OCRItem(text=str(text), bbox=(int(min(xs)), int(min(ys)), int(max(xs)), int(max(ys))),
                                 confidence=round(float(score), 4)))
        return items


@lru_cache
def _rapid() -> RapidOCRProvider:
    return RapidOCRProvider()


def get_ocr_provider(settings: Settings | None = None) -> OCRProvider:
    settings = settings or get_settings()
    if settings.ocr_provider == "rapidocr":
        return _rapid()
    return NoOCR()
