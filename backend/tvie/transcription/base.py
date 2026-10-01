"""Transcription provider interface + factory."""
from __future__ import annotations

import json
import math
import subprocess
import sys
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Protocol

from tvie.config import Settings, get_settings

# Biases Whisper's decoder toward correct spelling of trading vocabulary.
TRADING_GLOSSARY_PROMPT = (
    "Trading terms: fair value gap (FVG), inverse FVG, order block, breaker, liquidity sweep, buy-side liquidity, "
    "sell-side liquidity, equal highs, equal lows, break of structure (BOS), change of character (CHoCH), "
    "market structure shift (MSS), displacement, premium, discount, PDH, PDL, Asian session, London, New York, "
    "killzone, XAUUSD, gold, ATR, risk to reward, consequent encroachment, change in the state of delivery (CISD), "
    "PD array, optimal trade entry (OTE), SIBI, BISI, suspension block, rejection block, propulsion block, liquidity void, "
    "silver bullet, turtle soup, NWOG, NDOG, last down-close candle, relative equal lows, NQ, ES."
)


@dataclass
class Segment:
    start: float
    end: float
    text: str
    confidence: float | None = None
    no_speech_prob: float | None = None
    words: list[dict] | None = None


@dataclass
class TranscriptResult:
    provider: str
    model: str | None
    language: str | None
    duration_sec: float | None
    segments: list[Segment] = field(default_factory=list)
    est_cost_usd: float = 0.0
    note: str | None = None

    def to_json(self) -> dict:
        return asdict(self)

    @classmethod
    def from_json(cls, d: dict) -> "TranscriptResult":
        segs = [Segment(**s) for s in d.pop("segments", [])]
        return cls(**d, segments=segs)


class TranscriptionProvider(Protocol):
    name: str
    model: str | None

    def transcribe(self, wav_path: Path) -> TranscriptResult: ...


class NoTranscription:
    name = "none"
    model = None

    def transcribe(self, wav_path: Path) -> TranscriptResult:
        return TranscriptResult("none", None, None, None, [], note="transcription disabled (TVIE_TRANSCRIPTION_PROVIDER=none)")


class FasterWhisperProvider:
    """Local Whisper via faster-whisper, run in a subprocess.

    Isolation reasons: (1) PyAV and OpenCV bundle conflicting libav dylibs on macOS;
    (2) a crash or OOM in the model must not take down the API server or pipeline.
    """

    name = "faster_whisper"

    def __init__(self, settings: Settings):
        self.model = settings.whisper_model
        self.device = settings.whisper_device
        self.compute_type = settings.whisper_compute_type

    def transcribe(self, wav_path: Path) -> TranscriptResult:
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "out.json"
            cmd = [sys.executable, "-m", "tvie.transcription.fw_worker", str(wav_path), str(out),
                   self.model, self.device, self.compute_type, TRADING_GLOSSARY_PROMPT]
            proc = subprocess.run(cmd, capture_output=True, timeout=6 * 3600, check=False)
            if proc.returncode != 0 or not out.exists():
                raise RuntimeError(f"faster-whisper worker failed: {proc.stderr.decode(errors='replace')[-1500:]}")
            return TranscriptResult.from_json(json.loads(out.read_text()))


class OpenAIWhisperProvider:
    """OpenAI speech-to-text API (``whisper-1``, verbose_json with segment timestamps).

    Requires OPENAI_API_KEY. Cost estimate uses the published $0.006/minute rate; verify
    current pricing before large batch runs.
    """

    name = "openai"
    model = "whisper-1"
    USD_PER_MIN = 0.006
    MAX_BYTES = 25 * 1024 * 1024

    def __init__(self, settings: Settings):
        if not settings.openai_api_key:
            raise RuntimeError("OPENAI_API_KEY is not set")
        self._key = settings.openai_api_key.get_secret_value()

    def transcribe(self, wav_path: Path) -> TranscriptResult:
        import httpx

        from tvie.video.ffmpeg import run_ffmpeg

        with tempfile.TemporaryDirectory() as td:
            # compress to mono 16k mp3 to fit the 25MB API limit
            mp3 = Path(td) / "a.mp3"
            run_ffmpeg(["-y", "-i", str(wav_path), "-ac", "1", "-ar", "16000", "-b:a", "48k", str(mp3)])
            if mp3.stat().st_size > self.MAX_BYTES:
                raise RuntimeError("audio exceeds OpenAI 25MB limit even after compression; chunking not implemented")
            with open(mp3, "rb") as f:
                r = httpx.post(
                    "https://api.openai.com/v1/audio/transcriptions",
                    headers={"Authorization": f"Bearer {self._key}"},
                    data={"model": self.model, "response_format": "verbose_json", "prompt": TRADING_GLOSSARY_PROMPT,
                          "timestamp_granularities[]": "segment"},
                    files={"file": ("a.mp3", f, "audio/mpeg")},
                    timeout=600,
                )
            r.raise_for_status()
            d = r.json()
        segs = [
            Segment(start=s["start"], end=s["end"], text=s["text"].strip(),
                    confidence=round(math.exp(s["avg_logprob"]), 4) if "avg_logprob" in s else None,
                    no_speech_prob=s.get("no_speech_prob"))
            for s in d.get("segments", [])
        ]
        dur = d.get("duration")
        return TranscriptResult(self.name, self.model, d.get("language"), dur, segs,
                                est_cost_usd=round((dur or 0) / 60 * self.USD_PER_MIN, 4))


def get_transcription_provider(settings: Settings | None = None) -> TranscriptionProvider:
    settings = settings or get_settings()
    if settings.transcription_provider == "faster_whisper":
        return FasterWhisperProvider(settings)
    if settings.transcription_provider == "openai":
        return OpenAIWhisperProvider(settings)
    return NoTranscription()
