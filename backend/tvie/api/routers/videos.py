from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

import re
import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel
from fastapi.responses import FileResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from tvie.api.deps import JOBS, executor, row
from tvie.config import get_settings
from tvie.db.models import (Claim, ConceptMention, Detection, Event, Frame, FrameClassification, OCRResult, PipelineRun,
                            Sequence, Setup, TranscriptSegment, Video)
from tvie.db.session import get_db
from tvie.pipeline.orchestrator import STAGES, VideoPipeline
from tvie.video.ingest import ALLOWED_EXTENSIONS, IngestError, ingest_video, sanitize_filename

router = APIRouter(prefix="/api", tags=["videos"])


def _enqueue(video_id: str, stages: list[str] | None = None) -> None:
    JOBS[video_id] = {"state": "queued", "stage": None}

    def progress(stage: str, status: str) -> None:
        JOBS[video_id] = {"state": "running", "stage": stage, "stage_status": status}

    def job() -> None:
        try:
            st = VideoPipeline(video_id, stages=stages, progress=progress).run()
            JOBS[video_id] = {"state": "done", "status": st}
        except Exception as exc:  # noqa: BLE001
            JOBS[video_id] = {"state": "error", "error": repr(exc)}

    executor().submit(job)


@router.get("/videos")
def list_videos(db: Session = Depends(get_db)):
    out = []
    for v in db.scalars(select(Video).order_by(Video.imported_at.desc())):
        d = row(v, exclude={"stored_path"})
        d["events"] = db.scalar(select(func.count()).select_from(Event).where(Event.video_id == v.id))
        d["claims"] = db.scalar(select(func.count()).select_from(Claim).where(Claim.video_id == v.id))
        d["frames"] = db.scalar(select(func.count()).select_from(Frame).where(Frame.video_id == v.id))
        d["job"] = JOBS.get(v.id)
        out.append(d)
    return out


@router.post("/videos")
async def upload_video(file: UploadFile = File(...), symbol: str | None = Form(None), timeframe: str | None = Form(None),
                       creator: str | None = Form(None), title: str | None = Form(None), source: str | None = Form(None),
                       process: bool = Form(True), db: Session = Depends(get_db)):
    name = sanitize_filename(file.filename or "upload")
    if Path(name).suffix.lower() not in ALLOWED_EXTENSIONS:
        raise HTTPException(400, f"unsupported file type; allowed {sorted(ALLOWED_EXTENSIONS)}")
    limit = get_settings().max_upload_mb * 1024 * 1024
    tmpdir = Path(tempfile.mkdtemp(dir=get_settings().path("uploads")))
    tmp = tmpdir / name
    size = 0
    with open(tmp, "wb") as f:
        while chunk := await file.read(1 << 20):
            size += len(chunk)
            if size > limit:
                shutil.rmtree(tmpdir, ignore_errors=True)
                raise HTTPException(413, "file too large")
            f.write(chunk)
    try:
        r = ingest_video(db, tmp, original_name=name, source=source or f"upload:{name}", creator=creator, title=title,
                         symbol=symbol, timeframe=timeframe, move=True)
    except IngestError as exc:
        raise HTTPException(400, str(exc)) from exc
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
    if process and not r.duplicate:
        _enqueue(r.video.id)
    return {"video": row(r.video, exclude={"stored_path"}), "duplicate": r.duplicate}


class URLRequest(BaseModel):
    url: str
    limit: int = 10
    symbol: str | None = None
    timeframe: str | None = None
    process: bool = True
    audio_only: bool = False
    delete_media: bool = False


@router.post("/videos/url")
def ingest_from_url(req: URLRequest):
    """Download a video / playlist / channel (yt-dlp) and ingest each video. Runs as a background job."""
    if not re.match(r"^https?://", req.url.strip()):
        raise HTTPException(400, "URL must start with http(s)://")
    if not 1 <= req.limit <= 2000:
        raise HTTPException(400, "limit must be 1..2000")
    job_id = f"url_{uuid.uuid4().hex[:10]}"
    JOBS[job_id] = {"state": "queued", "url": req.url, "kind": "url"}

    def job() -> None:
        from tvie.db.session import SessionLocal
        from tvie.video.youtube import ingest_url

        def prog(stage: str, d: dict) -> None:
            JOBS[job_id] = {**JOBS[job_id], "state": "running", "stage": stage, **d}

        def after(video_id: str) -> str | None:
            if not req.process:
                return None
            JOBS[video_id] = {"state": "running", "stage": "audio"}
            st = VideoPipeline(video_id, progress=lambda stage, status: JOBS.__setitem__(
                video_id, {"state": "running", "stage": stage, "stage_status": status})).run()
            JOBS[video_id] = {"state": "done", "status": st}
            if req.delete_media:
                from tvie.pipeline.orchestrator import delete_media

                delete_media(video_id)
            return st

        try:
            with SessionLocal() as db:
                res = ingest_url(db, req.url, limit=req.limit, symbol=req.symbol, timeframe=req.timeframe,
                                 max_height=get_settings().url_max_height, audio_only=req.audio_only,
                                 after_ingest=after, on_progress=prog)
            JOBS[job_id] = {**JOBS[job_id], "state": "done", "results": res}
        except Exception as exc:  # noqa: BLE001
            JOBS[job_id] = {**JOBS[job_id], "state": "error", "error": str(exc)[:500]}

    executor().submit(job)
    return {"job_id": job_id}


@router.get("/jobs")
def jobs():
    return {k: v for k, v in JOBS.items() if v.get("kind") == "url"}


@router.post("/videos/{video_id}/process")
def reprocess(video_id: str, stages: str | None = None, db: Session = Depends(get_db)):
    if not db.get(Video, video_id):
        raise HTTPException(404)
    st = stages.split(",") if stages else None
    if st and any(s not in STAGES for s in st):
        raise HTTPException(400, f"stages must be among {STAGES}")
    _enqueue(video_id, st)
    return {"queued": video_id, "stages": st or STAGES}


@router.get("/videos/{video_id}")
def get_video(video_id: str, db: Session = Depends(get_db)):
    v = db.get(Video, video_id)
    if not v:
        raise HTTPException(404)
    runs = db.scalars(select(PipelineRun).where(PipelineRun.video_id == video_id).order_by(PipelineRun.started_at)).all()
    latest: dict[str, dict] = {}
    for r in runs:
        latest[r.stage] = row(r)
    return {**row(v, exclude={"stored_path"}), "pipeline": [latest[s] for s in STAGES if s in latest],
            "job": JOBS.get(video_id), "est_cost_usd": round(sum(r.est_cost_usd or 0 for r in runs), 6)}


@router.get("/videos/{video_id}/media")
def media(video_id: str, db: Session = Depends(get_db)):
    v = db.get(Video, video_id)
    if not v or not Path(v.stored_path).exists():
        raise HTTPException(404)
    mt = {".mp4": "video/mp4", ".mov": "video/quicktime", ".webm": "video/webm", ".mkv": "video/x-matroska"}
    return FileResponse(v.stored_path, media_type=mt.get(Path(v.stored_path).suffix.lower(), "application/octet-stream"))


@router.get("/videos/{video_id}/transcript")
def transcript(video_id: str, db: Session = Depends(get_db)):
    segs = db.scalars(select(TranscriptSegment).where(TranscriptSegment.video_id == video_id).order_by(TranscriptSegment.idx)).all()
    mentions = db.scalars(select(ConceptMention).where(ConceptMention.video_id == video_id, ConceptMention.segment_id.is_not(None))).all()
    by_seg: dict[str, list] = {}
    for m in mentions:
        by_seg.setdefault(m.segment_id, []).append({"concept": m.concept_key, "surface": m.surface_text, "t": m.time_sec,
                                                    "direction": m.direction, "negated": m.negated,
                                                    "hypothetical": m.hypothetical, "confidence": m.confidence,
                                                    "match_kind": m.match_kind})
    return [{**row(s, exclude={"words"}), "mentions": by_seg.get(s.id, [])} for s in segs]


@router.get("/videos/{video_id}/frames")
def frames(video_id: str, db: Session = Depends(get_db)):
    out = []
    for f in db.scalars(select(Frame).where(Frame.video_id == video_id).order_by(Frame.timestamp_sec)):
        cl = db.scalar(select(FrameClassification).where(FrameClassification.frame_id == f.id))
        out.append({**row(f, exclude={"path"}), "classification": row(cl) if cl else None})
    return out


@router.get("/frames/{frame_id}")
def frame_detail(frame_id: str, db: Session = Depends(get_db)):
    f = db.get(Frame, frame_id)
    if not f:
        raise HTTPException(404)
    cl = db.scalar(select(FrameClassification).where(FrameClassification.frame_id == f.id))
    return {**row(f, exclude={"path"}), "classification": row(cl) if cl else None,
            "ocr": [row(o) for o in db.scalars(select(OCRResult).where(OCRResult.frame_id == f.id))],
            "detections": [row(d) for d in db.scalars(select(Detection).where(Detection.frame_id == f.id))]}


@router.get("/frames/{frame_id}/image")
def frame_image(frame_id: str, db: Session = Depends(get_db)):
    f = db.get(Frame, frame_id)
    if not f or not Path(f.path).exists():
        raise HTTPException(404)
    return FileResponse(f.path, media_type="image/jpeg")


@router.get("/videos/{video_id}/timeline")
def timeline(video_id: str, db: Session = Depends(get_db)):
    return {
        "events": [row(e) for e in db.scalars(select(Event).where(Event.video_id == video_id).order_by(Event.timestamp_sec))],
        "claims": [row(c) for c in db.scalars(select(Claim).where(Claim.video_id == video_id).order_by(Claim.start_sec))],
        "sequences": [row(s) for s in db.scalars(select(Sequence).where(Sequence.video_id == video_id))],
        "setups": [row(s) for s in db.scalars(select(Setup).where(Setup.video_id == video_id))],
    }


@router.delete("/videos/{video_id}")
def delete_video(video_id: str, db: Session = Depends(get_db)):
    v = db.get(Video, video_id)
    if not v:
        raise HTTPException(404)
    d = get_settings().videos_dir / video_id
    from sqlalchemy import delete as sa_delete

    from tvie.db.models import EvidenceLink

    owners = [e.id for e in db.scalars(select(Event).where(Event.video_id == video_id))] + \
             [c.id for c in db.scalars(select(Claim).where(Claim.video_id == video_id))]
    if owners:  # evidence links are generic (no FK), so clean them explicitly
        db.execute(sa_delete(EvidenceLink).where(EvidenceLink.owner_id.in_(owners)))
    db.delete(v)
    db.commit()
    shutil.rmtree(d, ignore_errors=True)
    from tvie.hypotheses.service import regenerate_hypotheses

    regenerate_hypotheses(db)
    db.commit()
    return {"deleted": video_id}
