"""Safe FFmpeg wrapper.

* Always invoked with an argument list (never ``shell=True``), so file names cannot inject commands.
* Uses system ``ffmpeg`` if present, otherwise the static binary bundled with ``imageio-ffmpeg``.
* ``ffprobe`` is optional: metadata is parsed from ``ffmpeg -i`` when it is missing.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path


class FFmpegError(RuntimeError):
    pass


@lru_cache
def ffmpeg_exe() -> str:
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception as exc:  # pragma: no cover - environment specific
        raise FFmpegError("FFmpeg not found. Install ffmpeg or `pip install imageio-ffmpeg`.") from exc


@lru_cache
def ffprobe_exe() -> str | None:
    return shutil.which("ffprobe")


def run_ffmpeg(args: list[str], timeout: float = 3600) -> subprocess.CompletedProcess:
    cmd = [ffmpeg_exe(), "-hide_banner", "-nostdin", *args]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=timeout, check=False)
    except subprocess.TimeoutExpired as exc:
        raise FFmpegError(f"ffmpeg timed out after {timeout}s") from exc
    if proc.returncode != 0:
        tail = proc.stderr.decode(errors="replace")[-1500:]
        raise FFmpegError(f"ffmpeg failed (code {proc.returncode}): {tail}")
    return proc


@dataclass
class MediaInfo:
    duration_sec: float | None
    width: int | None
    height: int | None
    fps: float | None
    video_codec: str | None
    has_audio: bool
    audio_codec: str | None
    container: str | None


_DUR = re.compile(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)")
_VID = re.compile(r"Stream #\S+.*?: Video: (\w+).*?, (\d{2,5})x(\d{2,5})")
_FPS = re.compile(r"(\d+(?:\.\d+)?) fps")
_AUD = re.compile(r"Stream #\S+.*?: Audio: (\w+)")
_INPUT = re.compile(r"Input #0, ([^,]+)")


def probe(path: str | Path) -> MediaInfo:
    path = str(path)
    if ffprobe_exe():
        proc = subprocess.run(
            [ffprobe_exe(), "-v", "error", "-print_format", "json", "-show_streams", "-show_format", path],
            capture_output=True, timeout=60, check=False,
        )
        if proc.returncode == 0:
            data = json.loads(proc.stdout or b"{}")
            v = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), None)
            a = next((s for s in data.get("streams", []) if s.get("codec_type") == "audio"), None)
            fps = None
            if v and v.get("avg_frame_rate") and v["avg_frame_rate"] != "0/0":
                n, d = v["avg_frame_rate"].split("/")
                fps = float(n) / float(d) if float(d) else None
            return MediaInfo(
                duration_sec=float(data.get("format", {}).get("duration") or 0) or None,
                width=v.get("width") if v else None,
                height=v.get("height") if v else None,
                fps=fps,
                video_codec=v.get("codec_name") if v else None,
                has_audio=a is not None,
                audio_codec=a.get("codec_name") if a else None,
                container=data.get("format", {}).get("format_name"),
            )
    # Fallback: parse `ffmpeg -i` banner (exit code is non-zero because no output is given).
    proc = subprocess.run([ffmpeg_exe(), "-hide_banner", "-nostdin", "-i", path], capture_output=True, timeout=60, check=False)
    err = proc.stderr.decode(errors="replace")
    if "Invalid data found" in err or "No such file" in err:
        raise FFmpegError(f"not a readable media file: {err[-300:]}")
    dur = _DUR.search(err)
    vid = _VID.search(err)
    aud = _AUD.search(err)
    fps = None
    if vid:
        line = err[vid.start(): err.find("\n", vid.start())]
        fm = _FPS.search(line)
        fps = float(fm.group(1)) if fm else None
    inp = _INPUT.search(err)
    return MediaInfo(
        duration_sec=(int(dur.group(1)) * 3600 + int(dur.group(2)) * 60 + float(dur.group(3))) if dur else None,
        width=int(vid.group(2)) if vid else None,
        height=int(vid.group(3)) if vid else None,
        fps=fps,
        video_codec=vid.group(1) if vid else None,
        has_audio=aud is not None,
        audio_codec=aud.group(1) if aud else None,
        container=inp.group(1) if inp else None,
    )


def extract_audio_wav(src: str | Path, dst: str | Path, sample_rate: int = 16000) -> Path:
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    run_ffmpeg(["-y", "-i", str(src), "-vn", "-ac", "1", "-ar", str(sample_rate), "-c:a", "pcm_s16le", str(dst)])
    return dst


def extract_frame(src: str | Path, t_sec: float, dst: str | Path, max_width: int | None = None) -> Path:
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    args = ["-y", "-ss", f"{max(t_sec, 0):.3f}", "-i", str(src), "-frames:v", "1"]
    if max_width:
        args += ["-vf", f"scale='min({max_width},iw)':-2"]
    args += ["-q:v", "3", str(dst)]
    run_ffmpeg(args, timeout=120)
    return dst


def iter_gray_frames(src: str | Path, fps: float, width: int = 320):
    """Stream small grayscale frames (for change detection) without writing to disk.

    Yields (t_sec, np.ndarray[h, w] uint8).
    """
    import numpy as np

    info = probe(src)
    if not info.width or not info.height:
        raise FFmpegError("no video stream")
    h = int(round(info.height * width / info.width / 2) * 2)
    cmd = [ffmpeg_exe(), "-hide_banner", "-nostdin", "-loglevel", "error", "-i", str(src),
           "-vf", f"fps={fps},scale={width}:{h}", "-f", "rawvideo", "-pix_fmt", "gray", "-"]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    frame_bytes = width * h
    i = 0
    try:
        assert proc.stdout is not None
        while True:
            buf = proc.stdout.read(frame_bytes)
            if len(buf) < frame_bytes:
                break
            yield i / fps, np.frombuffer(buf, dtype=np.uint8).reshape(h, width)
            i += 1
    finally:
        proc.stdout.close() if proc.stdout else None
        proc.kill()
        proc.wait()
