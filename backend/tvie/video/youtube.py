"""Ingest from YouTube (or any yt-dlp-supported site) by URL: single videos, playlists, channels.

* Resolves playlists/channels to entries WITHOUT downloading (flat extraction), applies a limit,
  and skips videos already in the database (matched by platform video id) before downloading.
* Downloads at most ``max_height`` (default 1080p — enough for OCR of price axes, much smaller than 4K),
  merges to MP4 with the same FFmpeg the pipeline uses, then hands the file to the normal ingest path.
* Keeps source metadata (url, channel → creator, upload date, title, tags) for provenance.

Only download videos you are permitted to download (platform terms / copyright). Downloads are stored
locally under data/videos/<id>/ and are never re-published by this tool.
"""
from __future__ import annotations

import os
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from tvie.config import get_settings
from tvie.db.models import Video
from tvie.log import get_logger
from tvie.video.ffmpeg import ffmpeg_exe
from tvie.video.ingest import IngestResult, ingest_video

log = get_logger("tvie.youtube")

JS_RUNTIME_CANDIDATES = [
    shutil.which("deno"),
    str(Path.home() / ".deno" / "bin" / "deno"),
    str(Path.home() / "youtube-audio-extractor" / "vendor" / "bin" / "deno"),
    "/usr/local/bin/deno",
    "/opt/homebrew/bin/deno",
]


class URLIngestError(RuntimeError):
    pass


def _ensure_js_runtime() -> str | None:
    """yt-dlp needs a JS runtime (Deno) to decipher YouTube formats; without it formats silently vanish."""
    for c in [os.environ.get("TVIE_DENO_PATH"), *JS_RUNTIME_CANDIDATES]:
        if c and os.path.isfile(c) and os.access(c, os.X_OK):
            d = str(Path(c).parent)
            if d not in os.environ.get("PATH", "").split(os.pathsep):
                os.environ["PATH"] = d + os.pathsep + os.environ.get("PATH", "")
            return c
    return None


def _base_opts() -> dict[str, Any]:
    _ensure_js_runtime()
    opts: dict[str, Any] = {"quiet": True, "no_warnings": True, "noprogress": True,
                            "ffmpeg_location": ffmpeg_exe(), "socket_timeout": 30, "retries": 3}
    browser = os.environ.get("TVIE_YTDLP_COOKIES_BROWSER", "").strip()
    if browser and browser != "none":
        opts["cookiesfrombrowser"] = (browser,)  # for age-restricted / members videos you have access to
    return opts


@dataclass
class Entry:
    id: str
    url: str
    title: str | None
    channel: str | None
    duration: float | None


def _is_collection(e: dict) -> bool:
    """True for flat entries that point at a playlist / channel tab rather than a single video."""
    link = str(e.get("url") or e.get("webpage_url") or "")
    return (e.get("_type") == "playlist" or e.get("ie_key") in ("YoutubeTab", "YoutubePlaylist")
            or "playlist?list=" in link or "/playlists" in link or "/@" in link and "/watch" not in link)


def resolve(url: str, limit: int = 25, _depth: int = 0) -> list[Entry]:
    """Expand a video / playlist / channel (incl. a channel's /playlists page) into VIDEO entries (no download).

    Collections found inside collections (e.g. the playlists listed on /@channel/playlists) are expanded
    recursively, so every returned Entry is a single video."""
    import yt_dlp

    opts = {**_base_opts(), "extract_flat": "in_playlist", "skip_download": True, "playlistend": limit}
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False)
    if info is None:
        raise URLIngestError(f"could not resolve {url}")
    raw = info.get("entries")
    items = [info] if raw is None else list(raw)
    out: list[Entry] = []
    seen: set[str] = set()

    def walk(xs: list, depth: int) -> None:
        for e in xs:
            if not e or len(out) >= limit:
                continue
            if e.get("_type") == "playlist" and e.get("entries"):
                walk(list(e["entries"]), depth)
                continue
            if raw is not None and _is_collection(e):
                if depth < 2:  # e.g. one playlist listed on a channel's /playlists page
                    link = e.get("url") or e.get("webpage_url")
                    for sub in resolve(link, limit - len(out), depth + 1) if link else []:
                        if sub.id not in seen and len(out) < limit:
                            seen.add(sub.id)
                            out.append(sub)
                continue
            vid = e.get("id")
            if not vid or vid in seen:
                continue
            seen.add(vid)
            link = e.get("webpage_url") or e.get("url") or url
            if link and not str(link).startswith("http"):
                link = f"https://www.youtube.com/watch?v={vid}"
            out.append(Entry(vid, link, e.get("title"), e.get("channel") or e.get("uploader") or info.get("channel"),
                             e.get("duration")))

    walk(items, _depth)
    return out[:limit]


def already_ingested(db: Session, platform_id: str) -> Video | None:
    for v in db.scalars(select(Video).where(Video.source.is_not(None))):
        if (v.meta or {}).get("platform_id") == platform_id:
            return v
    return None


def download(entry: Entry, out_dir: Path, max_height: int = 1080) -> tuple[Path, dict[str, Any]]:
    import yt_dlp

    fmt = (f"bv*[height<={max_height}][ext=mp4]+ba[ext=m4a]/bv*[height<={max_height}]+ba/"
           f"b[height<={max_height}]/b")
    if "playlist?list=" in entry.url or "/playlists" in entry.url:
        raise URLIngestError(f"refusing to download a playlist as a single video: {entry.url}")
    opts = {**_base_opts(), "format": fmt, "merge_output_format": "mp4",
            "outtmpl": str(out_dir / "%(id)s.%(ext)s"), "noplaylist": True, "playlist_items": "1"}
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(entry.url, download=True)
        if info.get("_type") == "playlist":
            raise URLIngestError(f"URL resolved to a playlist, not a video: {entry.url}")
        path = Path(ydl.prepare_filename(info))
    if path.suffix.lower() not in (".mp4", ".mkv", ".webm", ".mov"):
        alt = path.with_suffix(".mp4")
        path = alt if alt.exists() else path
    if not path.exists():
        cands = sorted(out_dir.glob(f"{entry.id}.*"))
        if not cands:
            raise URLIngestError(f"download produced no file for {entry.url}")
        path = cands[0]
    meta = {
        "platform": info.get("extractor_key"), "platform_id": info.get("id"), "url": info.get("webpage_url") or entry.url,
        "channel": info.get("channel") or info.get("uploader"), "channel_url": info.get("channel_url"),
        "upload_date": info.get("upload_date"), "title": info.get("title"),
        "description": (info.get("description") or "")[:2000], "tags": (info.get("tags") or [])[:30],
        "view_count": info.get("view_count"), "downloaded_height": info.get("height"),
    }
    return path, meta


def ingest_url(db: Session, url: str, *, limit: int = 25, symbol: str | None = None, timeframe: str | None = None,
               max_height: int = 1080, max_minutes: float | None = None,
               on_progress: Callable[[str, dict], None] | None = None) -> list[dict[str, Any]]:
    """Resolve, skip known videos, download, ingest. Returns one result dict per entry (never raises per entry)."""
    max_minutes = max_minutes if max_minutes is not None else get_settings().max_video_minutes
    progress = on_progress or (lambda stage, d: None)
    entries = resolve(url, limit)
    progress("resolved", {"count": len(entries)})
    results: list[dict[str, Any]] = []
    for i, e in enumerate(entries):
        rec: dict[str, Any] = {"platform_id": e.id, "url": e.url, "title": e.title}
        try:
            known = already_ingested(db, e.id)
            if known:
                rec.update(status="duplicate", video_id=known.id)
                results.append(rec)
                continue
            if e.duration and max_minutes and e.duration > max_minutes * 60:
                rec.update(status="skipped", reason=f"longer than {max_minutes} min")
                results.append(rec)
                continue
            progress("downloading", {"index": i + 1, "of": len(entries), "title": e.title})
            tmp = Path(tempfile.mkdtemp(dir=get_settings().path("uploads")))
            try:
                path, meta = download(e, tmp, max_height)
                r: IngestResult = ingest_video(db, path, original_name=f"{e.id}{path.suffix}", source=meta["url"],
                                               creator=meta["channel"], title=meta["title"], symbol=symbol,
                                               timeframe=timeframe, move=True)
                if not r.duplicate:
                    r.video.meta = {**(r.video.meta or {}), **{k: v for k, v in meta.items() if v is not None}}
                    db.commit()
                rec.update(status="duplicate" if r.duplicate else "ingested", video_id=r.video.id)
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
        except Exception as exc:  # noqa: BLE001 - one bad video must not stop a playlist
            db.rollback()
            rec.update(status="failed", error=str(exc)[:500])
            log.warning("url.failed", url=e.url, error=str(exc)[:300])
        results.append(rec)
    return results
