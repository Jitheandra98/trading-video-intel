"""Video ingestion: validate, sanitize, deduplicate (sha256), probe, register."""
from __future__ import annotations

import hashlib
import re
import shutil
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from tvie.config import get_settings
from tvie.db.models import Video, new_id
from tvie.log import get_logger
from tvie.video.ffmpeg import FFmpegError, probe

ALLOWED_EXTENSIONS = {".mp4", ".mov", ".mkv", ".webm"}
AUDIO_EXTENSIONS = {".m4a", ".mp3", ".opus", ".ogg", ".webm"}  # transcript-only (audio) ingest
log = get_logger("tvie.ingest")


class IngestError(ValueError):
    pass


def sanitize_filename(name: str) -> str:
    """Strip directories, control chars and anything outside a conservative charset."""
    name = Path(name.replace("\\", "/")).name
    name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    name = re.sub(r"[^A-Za-z0-9._ -]+", "_", name).strip(" .")
    name = re.sub(r"\s+", "_", name)
    return name[:200] or "video"


def sha256_file(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while b := f.read(chunk):
            h.update(b)
    return h.hexdigest()


@dataclass
class IngestResult:
    video: Video
    duplicate: bool


def ingest_video(
    db: Session,
    src_path: str | Path,
    *,
    original_name: str | None = None,
    source: str | None = None,
    creator: str | None = None,
    title: str | None = None,
    symbol: str | None = None,
    timeframe: str | None = None,
    move: bool = False,
    allow_audio_only: bool = False,
) -> IngestResult:
    settings = get_settings()
    src = Path(src_path)
    if not src.is_file():
        raise IngestError(f"file not found: {src}")
    filename = sanitize_filename(original_name or src.name)
    ext = Path(filename).suffix.lower()
    allowed = ALLOWED_EXTENSIONS | (AUDIO_EXTENSIONS if allow_audio_only else set())
    if ext not in allowed:
        raise IngestError(f"unsupported extension {ext!r}; allowed: {sorted(allowed)}")
    size = src.stat().st_size
    if size > settings.max_upload_mb * 1024 * 1024:
        raise IngestError(f"file too large ({size / 1e6:.0f} MB > {settings.max_upload_mb} MB)")
    try:
        info = probe(src)
    except FFmpegError as exc:
        raise IngestError(f"could not read media: {exc}") from exc
    audio_only = not info.width or not info.height
    if audio_only and not (allow_audio_only and info.has_audio):
        raise IngestError("file has no video stream")

    digest = sha256_file(src)
    existing = db.scalar(select(Video).where(Video.sha256 == digest))
    if existing:
        log.info("ingest.duplicate", video_id=existing.id, filename=filename)
        return IngestResult(existing, True)

    vid = new_id("vid")
    dest_dir = settings.videos_dir / vid
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"source{ext}"
    if move:
        shutil.move(str(src), dest)
    else:
        shutil.copy2(src, dest)

    video = Video(
        id=vid,
        filename=filename,
        stored_path=str(dest),
        sha256=digest,
        size_bytes=size,
        duration_sec=info.duration_sec,
        width=info.width,
        height=info.height,
        fps=info.fps,
        has_audio=info.has_audio,
        source=source,
        creator=creator,
        title=title or Path(filename).stem,
        symbol=symbol.upper() if symbol else None,
        timeframe=timeframe,
        status="QUEUED",
        stage_status={},
        meta={"video_codec": info.video_codec, "audio_codec": info.audio_codec, "container": info.container,
              "media": "audio_only" if audio_only else "video"},
    )
    db.add(video)
    db.commit()
    log.info("ingest.done", video_id=vid, filename=filename, duration=info.duration_sec, size_mb=round(size / 1e6, 1))
    return IngestResult(video, False)
