"""Continuous transcript text with char-offset <-> time mapping.

Segments are concatenated so sentences spanning segment boundaries can be analysed.
Word-level timestamps (when the ASR provides them) give precise mention times; otherwise
times are linearly interpolated within the segment.
"""
from __future__ import annotations

import bisect
import re
from dataclasses import dataclass

_SENT = re.compile(r"(?<=[.!?])\s+")


@dataclass
class SegRef:
    id: str
    start_char: int
    end_char: int
    start_sec: float
    end_sec: float
    confidence: float | None
    word_chars: list[int]     # char offsets (doc-level) of word starts
    word_times: list[float]


class TranscriptDoc:
    def __init__(self, segments: list[dict]):
        """segments: dicts with id, start, end, text, confidence, words (optional)."""
        parts: list[str] = []
        self.segs: list[SegRef] = []
        pos = 0
        for s in segments:
            text = (s.get("text") or "").strip()
            if not text:
                continue
            if parts:
                parts.append(" ")
                pos += 1
            start_char = pos
            parts.append(text)
            pos += len(text)
            wc, wt = [], []
            cursor = 0
            for w in s.get("words") or []:
                token = (w.get("word") or "").strip()
                if not token:
                    continue
                idx = text.find(token, cursor)
                if idx < 0:
                    continue
                wc.append(start_char + idx)
                wt.append(float(w["start"]))
                cursor = idx + len(token)
            self.segs.append(SegRef(s["id"], start_char, pos, float(s["start"]), float(s["end"]),
                                    s.get("confidence"), wc, wt))
        self.text = "".join(parts)
        self._starts = [g.start_char for g in self.segs]

    def segment_at(self, char_idx: int) -> SegRef | None:
        if not self.segs:
            return None
        i = max(0, bisect.bisect_right(self._starts, char_idx) - 1)
        return self.segs[i]

    def time_at(self, char_idx: int) -> float:
        seg = self.segment_at(char_idx)
        if seg is None:
            return 0.0
        if seg.word_chars:
            j = bisect.bisect_right(seg.word_chars, char_idx) - 1
            if j >= 0:
                return seg.word_times[j]
            return seg.start_sec
        span = max(1, seg.end_char - seg.start_char)
        frac = min(1.0, max(0.0, (char_idx - seg.start_char) / span))
        return seg.start_sec + frac * (seg.end_sec - seg.start_sec)

    def segments_between(self, c0: int, c1: int) -> list[SegRef]:
        return [g for g in self.segs if g.end_char > c0 and g.start_char < c1]

    def sentences(self, max_words: int = 45) -> list[tuple[int, int]]:
        """Punctuation-based sentences. ASR output is sometimes unpunctuated (one 'sentence' for minutes of
        speech), so over-long spans are additionally split at ASR segment boundaries."""
        out, start = [], 0
        for m in _SENT.finditer(self.text):
            out.append((start, m.start()))
            start = m.end()
        if start < len(self.text):
            out.append((start, len(self.text)))
        final: list[tuple[int, int]] = []
        for a, b in out:
            if b <= a:
                continue
            if len(self.text[a:b].split()) <= max_words:
                final.append((a, b))
                continue
            cuts = [g.start_char for g in self.segs if a < g.start_char < b]
            prev = a
            for cpos in cuts + [b]:
                if self.text[prev:cpos].strip():
                    final.append((prev, cpos))
                prev = cpos
        return final
