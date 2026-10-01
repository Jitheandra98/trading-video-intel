"""Generate a SYNTHETIC trading-education video with known ground truth.

Clearly labelled test fixture (the chart says "SYNTHETIC DEMO"). Narration is produced by
macOS `say` (or silent if unavailable); the chart is rendered from a hand-designed candle
series that contains, in order: equal lows (sell-side liquidity) -> sweep -> bullish
displacement -> bullish FVG -> bullish CHoCH -> retrace into FVG (first touch) -> continuation
to buy-side liquidity. Ground truth (scene times + expected events) is written next to the video.

Usage: python scripts/make_demo_video.py data/demo/demo_gold_setup.mp4
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from tvie.video.ffmpeg import ffmpeg_exe, run_ffmpeg  # noqa: E402

W, H = 1280, 720
CHART = (60, 70, 1130, 650)     # x0, y0, x1, y1 plotting area
AXIS_X = 1140
BG = (19, 23, 34)
GREEN, RED = (38, 166, 154), (239, 83, 80)

SCENES = [
    {"kind": "slide", "text": ["Gold London Session Model", "Lesson 4 - Liquidity and Displacement"],
     "say": "Welcome back. Today we look at a gold setup on the five minute chart, the London session model.", "bars": 0},
    {"kind": "chart", "bars": 30, "draw": ["ssl"],
     "say": "Here is gold. Notice the equal lows below. That is sell side liquidity resting under the market.",
     "expect": [{"type": "EQUAL_LOWS"}]},
    {"kind": "chart", "bars": 35, "draw": ["ssl", "sweep"],
     "say": "Price just swept the sell side liquidity, taking out those lows, and then closed back above.",
     "expect": [{"type": "LIQUIDITY_SWEEP", "direction": "SELL_SIDE"}]},
    {"kind": "chart", "bars": 37, "draw": ["ssl", "sweep", "fvg"],
     "say": "Now look at that displacement to the upside. A strong bullish candle, leaving a fair value gap.",
     "expect": [{"type": "DISPLACEMENT", "direction": "BULLISH"}, {"type": "FVG_CREATED", "direction": "BULLISH"}]},
    {"kind": "chart", "bars": 41, "draw": ["ssl", "sweep", "fvg", "choch"],
     "say": "Then we get a bullish change of character, breaking the last lower high.",
     "expect": [{"type": "CHOCH", "direction": "BULLISH"}]},
    {"kind": "chart", "bars": 45, "draw": ["ssl", "sweep", "fvg", "choch", "position"],
     "say": "Price retraces into the fair value gap. That is the first touch, and that is my entry. My stop goes below the sweep low.",
     "expect": [{"type": "RETRACEMENT"}, {"type": "FIRST_TOUCH"}, {"type": "ENTRY"}]},
    {"kind": "chart", "bars": 60, "draw": ["ssl", "sweep", "fvg", "choch", "position", "bsl"],
     "say": "And price continues higher into the buy side liquidity, which was our target.",
     "expect": [{"type": "CONTINUATION", "direction": "BULLISH"}, {"type": "TARGET"}]},
    {"kind": "slide", "text": ["The Rule", "Asian low swept in London", "+ bullish displacement + FVG", "-> buy the FVG retracement"],
     "say": "So the rule is simple. When price sweeps the Asian low during London and creates bullish displacement, "
            "I look for a retracement into the fair value gap. Then I target the buy side liquidity above.",
     "expect_claim": {"conditions": ["ASIA_LOW", "LONDON", "DISPLACEMENT"], "expectation": ["RETRACEMENT", "FVG", "BUY_SIDE_LIQUIDITY"]}},
    {"kind": "slide", "text": ["Thanks for watching"],
     "say": "I do not trade order blocks without displacement. Thanks for watching.", "bars": 0},
]


def candles() -> np.ndarray:
    """Hand-designed OHLC series (60 bars) for the story. Returns array [n, 4]."""
    rng = np.random.default_rng(3)
    o, h, l, c = [], [], [], []
    price = 2350.0
    path = list(np.linspace(2350, 2334, 30))
    for i in range(30):
        target = path[i] + rng.normal(0, 0.6)
        op, cl = price, target
        hi, lo = max(op, cl) + abs(rng.normal(0, 0.5)), min(op, cl) - abs(rng.normal(0, 0.5))
        if i in (18, 26):
            lo = 2331.0   # equal lows
        lo = max(lo, 2331.0) if i not in (18, 26) else lo
        o.append(op); h.append(hi); l.append(lo); c.append(cl); price = cl
    seq = [  # bars 30..59: (open, high, low, close)
        (2334.0, 2335.2, 2333.0, 2333.6), (2333.6, 2334.4, 2332.2, 2332.6), (2332.6, 2333.8, 2331.8, 2333.2),
        (2333.2, 2334.0, 2332.0, 2332.4),
        (2332.4, 2333.5, 2329.2, 2332.9),     # 34 sweep: wick below 2331, close back above
        (2332.9, 2340.6, 2332.6, 2340.1),     # 35 displacement
        (2340.1, 2341.3, 2337.6, 2340.8),     # 36 -> FVG [2333.5, 2337.6]
        (2340.8, 2342.0, 2339.9, 2341.6), (2341.6, 2343.4, 2341.0, 2343.0),  # 37-38 break lower high (choch)
        (2343.0, 2343.6, 2341.2, 2341.5), (2341.5, 2341.9, 2339.4, 2339.8),
        (2339.8, 2340.2, 2338.1, 2338.4), (2338.4, 2338.9, 2337.2, 2337.9),  # 41-42 retrace, touch FVG top
        (2337.9, 2340.5, 2337.5, 2340.2), (2340.2, 2342.4, 2339.8, 2342.1),
    ]
    p = 2342.1
    for i in range(15):
        op = p
        cl = p + 0.75 + rng.normal(0, 0.35)
        seq.append((op, max(op, cl) + 0.4, min(op, cl) - 0.3, cl))
        p = cl
    for row in seq:
        o.append(row[0]); h.append(row[1]); l.append(row[2]); c.append(row[3])
    return np.array([o, h, l, c]).T


def font(size: int):
    for p in ["/System/Library/Fonts/Supplemental/Arial.ttf", "/Library/Fonts/Arial.ttf",
              "/System/Library/Fonts/Helvetica.ttc", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"]:
        if Path(p).exists():
            return ImageFont.truetype(p, size)
    return ImageFont.load_default(size=size)


def render_chart(ohlc: np.ndarray, n: int, draw_items: list[str]) -> Image.Image:
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    f12, f16, f20 = font(14), font(16), font(20)
    lo_p, hi_p = 2326.0, 2356.0
    x0, y0, x1, y1 = CHART

    def y(p: float) -> float:
        return y1 - (p - lo_p) / (hi_p - lo_p) * (y1 - y0)

    bw = (x1 - x0) / 62
    def x(i: int) -> float:
        return x0 + (i + 0.5) * bw

    for p in range(2328, 2356, 4):  # grid + axis labels
        d.line([(x0, y(p)), (x1, y(p))], fill=(32, 37, 50))
        d.text((AXIS_X, y(p) - 8), f"{p:,.3f}", fill=(178, 181, 190), font=f12)
    d.text((10, 12), "XAUUSD  ·  5  ·  SYNTHETIC DEMO", fill=(220, 220, 220), font=f20)
    for t, lab in [(5, "07:00"), (20, "08:15"), (35, "09:30"), (50, "10:45")]:
        d.text((x(t) - 18, y1 + 12), lab, fill=(150, 150, 160), font=f12)

    if "ssl" in draw_items:
        d.line([(x(14), y(2331.0)), (x(60), y(2331.0))], fill=(200, 200, 210), width=2)
        d.text((x(14), y(2331.0) + 4), "SSL", fill=(220, 220, 230), font=f16)
    if "fvg" in draw_items:
        d.rectangle([x(35), y(2337.6), x(61), y(2333.5)], fill=(30, 110, 90))
        d.text((x(52), y(2337.6) + 2), "FVG", fill=(235, 235, 235), font=f16)
    if "position" in draw_items:
        d.rectangle([x(43), y(2345.0), x(52), y(2337.6)], fill=(30, 120, 80))   # target zone (green, above)
        d.rectangle([x(43), y(2337.6), x(52), y(2328.8)], fill=(140, 40, 45))   # stop zone (red, below)
        d.text((x(43), y(2345.0) - 22), "E 2337.600  SL 2328.800  TP 2345.000", fill=(235, 235, 235), font=f16)
    for i in range(n):
        o, h, l, c = ohlc[i]
        col = GREEN if c >= o else RED
        d.line([(x(i), y(h)), (x(i), y(l))], fill=col, width=1)
        top, bot = y(max(o, c)), y(min(o, c))
        d.rectangle([x(i) - bw * 0.35, top, x(i) + bw * 0.35, max(bot, top + 1)], fill=col)
    if "sweep" in draw_items:
        d.text((x(33) - 10, y(2329.2) + 6), "Sweep", fill=(255, 200, 80), font=f16)
    if "choch" in draw_items:
        d.line([(x(28), y(2342.0)), (x(39), y(2342.0))], fill=(120, 160, 255), width=1)
        d.text((x(31), y(2342.0) - 22), "CHoCH", fill=(140, 180, 255), font=f16)
    if "bsl" in draw_items:
        d.line([(x(2), y(2350.4)), (x(61), y(2350.4))], fill=(200, 200, 210), width=2)
        d.text((x(2), y(2350.4) - 22), "BSL", fill=(220, 220, 230), font=f16)
    return img


def render_slide(lines: list[str]) -> Image.Image:
    img = Image.new("RGB", (W, H), (245, 245, 240))
    d = ImageDraw.Draw(img)
    for i, line in enumerate(lines):
        f = font(54 if i == 0 else 36)
        d.text((90, 200 + i * 90), line, fill=(25, 25, 30), font=f)
    return img


def tts(text: str, out_wav: Path) -> float:
    if shutil.which("say"):
        aiff = out_wav.with_suffix(".aiff")
        subprocess.run(["say", "-r", "175", "-o", str(aiff), text], check=True)
        run_ffmpeg(["-y", "-i", str(aiff), "-ac", "1", "-ar", "16000", str(out_wav)])
    else:  # silent placeholder of a plausible duration
        dur = max(2.0, len(text.split()) / 2.7)
        run_ffmpeg(["-y", "-f", "lavfi", "-i", "anullsrc=r=16000:cl=mono", "-t", f"{dur:.2f}", str(out_wav)])
    with wave.open(str(out_wav)) as w:
        return w.getnframes() / w.getframerate()


def main(out: str) -> None:
    out_path = Path(out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    ohlc = candles()
    truth = {"fixture": "SYNTHETIC demo video (not real market data)", "scenes": [], "ohlc": ohlc.round(3).tolist()}
    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        concat_lines, wavs, t = [], [], 0.0
        for k, sc in enumerate(SCENES):
            wav = tdp / f"s{k}.wav"
            dur = tts(sc["say"], wav) + 0.6
            wavs.append(wav)
            img = render_slide(sc["text"]) if sc["kind"] == "slide" else render_chart(ohlc, sc["bars"], sc.get("draw", []))
            png = tdp / f"s{k}.png"
            img.save(png)
            concat_lines += [f"file '{png}'", f"duration {dur:.3f}"]
            truth["scenes"].append({"index": k, "start": round(t, 2), "end": round(t + dur, 2), "kind": sc["kind"],
                                    "narration": sc["say"], "expect": sc.get("expect", []),
                                    "expect_claim": sc.get("expect_claim")})
            t += dur
        concat_lines.append(f"file '{tdp / f's{len(SCENES) - 1}.png'}'")
        (tdp / "frames.txt").write_text("\n".join(concat_lines))
        # pad each scene's narration to scene duration and concatenate
        padded = []
        for k, (wav, sc) in enumerate(zip(wavs, truth["scenes"])):
            pw = tdp / f"p{k}.wav"
            run_ffmpeg(["-y", "-i", str(wav), "-af", f"apad=whole_dur={sc['end'] - sc['start']:.3f}", str(pw)])
            padded.append(pw)
        (tdp / "audio.txt").write_text("\n".join(f"file '{p}'" for p in padded))
        run_ffmpeg(["-y", "-f", "concat", "-safe", "0", "-i", str(tdp / "audio.txt"), str(tdp / "audio.wav")])
        run_ffmpeg(["-y", "-f", "concat", "-safe", "0", "-i", str(tdp / "frames.txt"), "-i", str(tdp / "audio.wav"),
                    "-vf", "fps=10,format=yuv420p", "-c:v", "libx264", "-c:a", "aac", "-shortest", str(out_path)])
    out_path.with_suffix(".truth.json").write_text(json.dumps(truth, indent=1))
    print(f"wrote {out_path} ({t:.1f}s) and {out_path.with_suffix('.truth.json')} using {ffmpeg_exe()}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "data/demo/demo_gold_setup.mp4")
