"""Intelligent frame selection.

We never dump every frame. A low-resolution grayscale stream (``scan_fps``) is analysed
and a frame is *selected* for one or more reasons:

* ``first_frame``        – the opening frame
* ``interval``           – baseline: at least one frame every ``frame_interval_sec`` (if it changed)
* ``scene_change``       – large frame-to-frame change (layout switch, slide change, zoom)
* ``chart_change``       – cumulative change since the last kept frame (new candles, drawings,
                           cursor annotation) once motion has settled
* ``transcript_concept`` – the speaker mentioned a trading concept at this time

Near-duplicates are suppressed when BOTH the perceptual hash distance is small AND the
pixel-level difference is small (charts are globally similar, so pHash alone over-merges).
Suppressed candidates donate their reasons to the kept frame they duplicate.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import imagehash
import numpy as np
from PIL import Image

from tvie.video.ffmpeg import extract_frame, iter_gray_frames

PIXEL_DELTA = 25          # grey-level change that counts as "changed"
DUP_PIXEL_FRACTION = 0.0015  # at 320px scan width a few new candles/labels change ~0.2-1% of pixels
DUP_PIXEL_FRACTION_CONCEPT = 0.0005  # frames tied to a spoken concept are kept unless essentially identical


@dataclass
class Candidate:
    t: float
    reasons: list[str]
    change_score: float
    phash: imagehash.ImageHash
    small: np.ndarray
    extra: dict = field(default_factory=dict)


def _changed_fraction(a: np.ndarray, b: np.ndarray) -> float:
    return float((np.abs(a.astype(np.int16) - b.astype(np.int16)) > PIXEL_DELTA).mean())


def select_frames(
    video_path: str | Path,
    *,
    interval_sec: float = 5.0,
    scene_threshold: float = 0.30,
    chart_change_threshold: float = 0.02,
    scan_fps: float = 2.0,
    concept_times: list[float] | None = None,
    phash_distance: int = 6,
    max_frames: int = 600,
) -> list[Candidate]:
    concept_times = sorted(concept_times or [])
    ci = 0
    kept: list[Candidate] = []
    prev: np.ndarray | None = None
    last_kept_t = -1e9
    pending_change: tuple[float, float] | None = None  # (t when cumulative change crossed threshold, score)
    settle_frames = 0

    def consider(t: float, small: np.ndarray, reasons: list[str], score: float) -> None:
        nonlocal last_kept_t
        ph = imagehash.phash(Image.fromarray(small))
        # compare against the last few kept frames (recent context is where dupes come from)
        dup_frac = DUP_PIXEL_FRACTION_CONCEPT if "transcript_concept" in reasons else DUP_PIXEL_FRACTION
        for k in kept[-8:]:
            if (ph - k.phash) <= phash_distance and _changed_fraction(small, k.small) < dup_frac:
                for r in reasons:
                    if r not in k.reasons:
                        k.reasons.append(r)
                if "transcript_concept" in reasons:
                    k.extra.setdefault("concept_times", []).append(round(t, 2))
                return
        cand = Candidate(t=t, reasons=list(reasons), change_score=score, phash=ph, small=small.copy())
        if "transcript_concept" in reasons:
            cand.extra["concept_times"] = [round(t, 2)]
        kept.append(cand)
        last_kept_t = t

    for t, small in iter_gray_frames(video_path, fps=scan_fps):
        reasons: list[str] = []
        step = _changed_fraction(small, prev) if prev is not None else 1.0
        since_kept = _changed_fraction(small, kept[-1].small) if kept else 1.0

        if prev is None:
            reasons.append("first_frame")
        if prev is not None and step >= scene_threshold:
            reasons.append("scene_change")
        # chart change: cumulative drift since last kept frame, captured once motion settles
        if since_kept >= chart_change_threshold and pending_change is None:
            pending_change = (t, since_kept)
        if pending_change is not None:
            settle_frames = settle_frames + 1 if step < 0.01 else 0
            if settle_frames >= 1 or t - pending_change[0] >= 2.0:
                reasons.append("chart_change")
                pending_change, settle_frames = None, 0
        if t - last_kept_t >= interval_sec:
            reasons.append("interval")
        while ci < len(concept_times) and concept_times[ci] <= t:
            if "transcript_concept" not in reasons:
                reasons.append("transcript_concept")
            ci += 1

        if reasons:
            consider(t, small, reasons, max(step, since_kept))
            if "chart_change" in reasons or "scene_change" in reasons:
                pending_change = None
        prev = small

    if len(kept) > max_frames:
        # keep the most informative frames: scene changes and concept frames first, then by change score
        prio = sorted(
            kept,
            key=lambda c: ("transcript_concept" in c.reasons, "scene_change" in c.reasons, c.change_score),
            reverse=True,
        )[:max_frames]
        kept = sorted(prio, key=lambda c: c.t)
    return kept


def materialize(video_path: str | Path, candidates: list[Candidate], out_dir: Path, max_width: int,
                settle_sec: float = 0.25) -> list[dict]:
    """Extract full-resolution JPEGs for the selected candidates. Failures are per-frame.

    Frames are grabbed ``settle_sec`` after the scan time: a change is detected on the first
    scan frame after it happens, and seeking to exactly that time can return the frame before it.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    results = []
    for c in candidates:
        c.t = round(c.t + settle_sec, 3) if c.t > 0 else c.t
        path = out_dir / f"t{c.t:09.2f}.jpg"
        rec = {"t": c.t, "reasons": c.reasons, "change_score": round(c.change_score, 4), "extra": c.extra, "path": str(path)}
        try:
            if not path.exists():
                extract_frame(video_path, c.t, path, max_width=max_width)
            with Image.open(path) as im:
                rec["width"], rec["height"] = im.size
                rec["phash"] = str(imagehash.phash(im))
        except Exception as exc:  # a failed frame must not fail the video
            rec["error"] = repr(exc)
        results.append(rec)
    return results
