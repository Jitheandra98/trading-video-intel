"""Subprocess entry point for faster-whisper (see FasterWhisperProvider).

Usage: python -m tvie.transcription.fw_worker <wav> <out.json> <model> <device> <compute_type> <initial_prompt>
Does not import OpenCV (avoids the PyAV/OpenCV libav dylib clash on macOS).
"""
from __future__ import annotations

import json
import math
import sys


def main() -> None:
    wav, out, model_name, device, compute_type, prompt = sys.argv[1:7]
    from faster_whisper import WhisperModel

    model = WhisperModel(model_name, device=device, compute_type=compute_type)
    segments, info = model.transcribe(
        wav,
        vad_filter=True,
        word_timestamps=True,
        initial_prompt=prompt,
        condition_on_previous_text=False,  # reduces hallucinated repetition loops
    )
    segs = []
    for s in segments:
        words = [
            {"start": round(w.start, 3), "end": round(w.end, 3), "word": w.word, "p": round(w.probability, 4)}
            for w in (s.words or [])
        ]
        segs.append({
            "start": round(s.start, 3),
            "end": round(s.end, 3),
            "text": s.text.strip(),
            "confidence": round(math.exp(s.avg_logprob), 4),
            "no_speech_prob": round(s.no_speech_prob, 4),
            "words": words,
        })
    result = {
        "provider": "faster_whisper",
        "model": model_name,
        "language": info.language,
        "duration_sec": info.duration,
        "segments": segs,
        "est_cost_usd": 0.0,
        "note": None,
    }
    with open(out, "w") as f:
        json.dump(result, f)


if __name__ == "__main__":
    main()
