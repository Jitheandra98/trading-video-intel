"""Video processing pipeline.

Stages (each recorded as a PipelineRun with status, duration, provider/model, cost):

  audio -> transcribe -> concepts -> frames -> vision -> context -> events -> sequences
        -> claims -> setups -> hypotheses (global)

Fault tolerance:
* A failing frame is recorded and skipped; it never fails the video.
* A failing stage marks the video PARTIAL; stages that do not depend on it still run.
* Each stage commits independently, so a crash cannot leave a half-written stage
  (derived rows for a stage are deleted and rewritten inside one transaction).
Caching: transcripts by audio hash, OCR by frame-file hash, VLM by frame hash + prompt.
"""
from __future__ import annotations

import hashlib
import time
import traceback
from collections import Counter
from pathlib import Path
from typing import Any, Callable

import cv2
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session
from tenacity import retry, stop_after_attempt, wait_fixed

from tvie.cache import cache_get, cache_put, make_key
from tvie.config import get_settings
from tvie.db.models import (
    Claim, ConceptMention, Detection, Event, EvidenceLink, Frame, FrameClassification, OCRResult, PipelineRun,
    Sequence, Setup, TranscriptSegment, Video, new_id,
)
from tvie.db.session import SessionLocal
from tvie.frames.sampler import materialize, select_frames
from tvie.knowledge import claims as claims_mod
from tvie.knowledge import events as ev_mod
from tvie.knowledge.values import extract_values
from tvie.knowledge.setups import sequence_is_setup, setup_from_parts, setup_from_sequence, setup_is_meaningful
from tvie.knowledge.transcript_doc import TranscriptDoc
from tvie.log import get_logger
from tvie.ocr.base import OCRItem, get_ocr_provider
from tvie.ontology.normalizer import extract_mentions, normalize_text, parse_instruments, parse_timeframes
from tvie.ontology.registry import load_ontology
from tvie.transcription.base import TranscriptResult, get_transcription_provider
from tvie.video.ffmpeg import extract_audio_wav
from tvie.vision.detectors import DetectContext, all_detectors
from tvie.vision.screen import PROVIDER_NAME as SCREEN_PROVIDER
from tvie.vision.screen import analyze_screen

STAGES = ["audio", "transcribe", "concepts", "frames", "vision", "context", "events", "sequences", "claims",
          "setups", "hypotheses"]
CRITICAL = {"frames"}  # if these fail the video is FAILED rather than PARTIAL (SKIPPED does not count)
SEQUENCE_GAP_SEC = 90.0


class StageSkipped(Exception):
    pass


def _file_sha(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class VideoPipeline:
    def __init__(self, video_id: str, *, stages: list[str] | None = None, progress: Callable[[str, str], None] | None = None):
        self.video_id = video_id
        self.settings = get_settings()
        self.stages = stages or STAGES
        self.log = get_logger("tvie.pipeline", video_id=video_id)
        self.progress = progress or (lambda stage, status: None)
        self.work_dir = self.settings.videos_dir / video_id

    # ------------------------------------------------------------------ driver
    def run(self) -> str:
        with SessionLocal() as db:
            v = db.get(Video, self.video_id)
            if v is None:
                raise ValueError(f"unknown video {self.video_id}")
            v.status, v.error = "PROCESSING", None
            db.commit()
        results: dict[str, str] = {}
        for stage in self.stages:
            results[stage] = self._run_stage(stage)
        failed = [s for s, r in results.items() if r == "FAILED"]
        status = "COMPLETED" if not failed else ("FAILED" if set(failed) & CRITICAL else "PARTIAL")
        with SessionLocal() as db:
            v = db.get(Video, self.video_id)
            v.status = status
            v.stage_status = {**(v.stage_status or {}), **results}
            if failed:
                v.error = f"failed stages: {', '.join(failed)}"
            db.commit()
        self.log.info("pipeline.done", status=status, stages=results)
        return status

    def _run_stage(self, stage: str) -> str:
        fn = getattr(self, f"stage_{stage}")
        t0 = time.perf_counter()
        self.progress(stage, "PROCESSING")
        self.log.info("stage.start", stage=stage)
        info: dict[str, Any] = {}
        status, msg = "COMPLETED", None
        try:
            with SessionLocal() as db:
                out = fn(db, info)
                db.commit()
            if out == "CACHED":
                status = "CACHED"
            elif out == "PARTIAL":
                status = "PARTIAL"
        except StageSkipped as exc:
            status, msg = "SKIPPED", str(exc)
        except Exception as exc:  # noqa: BLE001 - stage isolation is the point
            status, msg = "FAILED", f"{exc!r}\n{traceback.format_exc()[-2000:]}"
            self.log.error("stage.failed", stage=stage, error=repr(exc))
        dur = round(time.perf_counter() - t0, 3)
        with SessionLocal() as db:
            db.add(PipelineRun(video_id=self.video_id, stage=stage, status=status, duration_sec=dur,
                               provider=info.pop("provider", None), model=info.pop("model", None),
                               est_cost_usd=info.pop("cost", 0.0), message=msg, stats=info))
            v = db.get(Video, self.video_id)
            v.stage_status = {**(v.stage_status or {}), stage: status}
            db.commit()
        self.log.info("stage.end", stage=stage, status=status, duration_s=dur, **{k: v for k, v in info.items() if not isinstance(v, (dict, list))})
        self.progress(stage, status)
        return status

    # ------------------------------------------------------------------ stages
    def _media_missing(self, db: Session) -> bool:
        v = db.get(Video, self.video_id)
        return bool((v.meta or {}).get("media_deleted")) or not Path(v.stored_path).exists()

    def stage_audio(self, db: Session, info: dict) -> str | None:
        v = db.get(Video, self.video_id)
        if self._media_missing(db):
            raise StageSkipped("source media deleted after processing; transcript and frames are kept")
        if not v.has_audio:
            raise StageSkipped("video has no audio track")
        wav = self.work_dir / "audio.wav"
        if wav.exists() and wav.stat().st_size > 0:
            info["path"] = str(wav)
            return "CACHED"
        extract_audio_wav(v.stored_path, wav)
        info["path"], info["bytes"] = str(wav), wav.stat().st_size
        return None

    def stage_transcribe(self, db: Session, info: dict) -> str | None:
        wav = self.work_dir / "audio.wav"
        if not wav.exists():
            if db.scalar(select(TranscriptSegment.id).where(TranscriptSegment.video_id == self.video_id).limit(1)):
                raise StageSkipped("no audio on disk; keeping existing transcript")
            raise StageSkipped("no audio extracted")
        provider = get_transcription_provider(self.settings)
        info["provider"], info["model"] = provider.name, provider.model
        key = make_key("transcript", _file_sha(wav), provider.name, provider.model, "glossary_v2")
        cached = cache_get(db, key)
        if cached:
            result = TranscriptResult.from_json(dict(cached))
            out = "CACHED"
        else:
            result = retry(stop=stop_after_attempt(2), wait=wait_fixed(2), reraise=True)(provider.transcribe)(wav)
            dur = (db.get(Video, self.video_id).duration_sec or 0)
            if not result.segments and dur > 60:
                # an empty transcript of a long video is a failure, never a cached result (audit R1-A8)
                raise RuntimeError(f"transcription returned no speech for a {dur/60:.0f}-minute video")
            cache_put(db, key, "transcript", result.to_json())
            out = None
        db.execute(delete(TranscriptSegment).where(TranscriptSegment.video_id == self.video_id))
        for i, s in enumerate(result.segments):
            db.add(TranscriptSegment(video_id=self.video_id, idx=i, start_sec=s.start, end_sec=s.end, text=s.text,
                                     normalized_text=normalize_text(s.text), confidence=s.confidence,
                                     no_speech_prob=s.no_speech_prob, words=s.words, provider=result.provider,
                                     model=result.model))
        info.update(segments=len(result.segments), language=result.language, cost=result.est_cost_usd, note=result.note)
        return out

    def _doc(self, db: Session) -> TranscriptDoc:
        segs = db.scalars(select(TranscriptSegment).where(TranscriptSegment.video_id == self.video_id)
                          .order_by(TranscriptSegment.idx)).all()
        return TranscriptDoc([{"id": s.id, "start": s.start_sec, "end": s.end_sec, "text": s.text,
                               "confidence": s.confidence, "words": s.words} for s in segs])

    def stage_concepts(self, db: Session, info: dict) -> None:
        onto = load_ontology()
        doc = self._doc(db)
        db.execute(delete(ConceptMention).where(ConceptMention.video_id == self.video_id, ConceptMention.ocr_id.is_(None)))
        mentions = extract_mentions(doc.text)
        for m in mentions:
            seg = doc.segment_at(m.start)
            db.add(ConceptMention(video_id=self.video_id, segment_id=seg.id if seg else None, concept_key=m.concept_key,
                                  surface_text=m.surface, char_start=m.start, char_end=m.end, time_sec=round(doc.time_at(m.start), 3),
                                  direction=m.direction, negated=m.negated, hypothetical=m.hypothetical,
                                  confidence=m.confidence, match_kind=m.match_kind, ontology_version=onto.version))
        info["mentions"] = len(mentions)
        info["top_concepts"] = dict(Counter(m.concept_key for m in mentions).most_common(10))

    def _audio_only(self, db: Session) -> bool:
        v = db.get(Video, self.video_id)
        return (v.meta or {}).get("media") == "audio_only"

    def stage_frames(self, db: Session, info: dict) -> None:
        if self._audio_only(db):
            raise StageSkipped("audio-only ingest (transcript pass); run `tvie upgrade-video` for chart analysis")
        if self._media_missing(db):
            raise StageSkipped("source media deleted after processing; existing frames are kept")
        v = db.get(Video, self.video_id)
        concept_times = [cm.time_sec for cm in db.scalars(select(ConceptMention).where(
            ConceptMention.video_id == self.video_id, ConceptMention.ocr_id.is_(None), ConceptMention.confidence >= 0.5))]
        cands = select_frames(v.stored_path, interval_sec=self.settings.frame_interval_sec,
                              scene_threshold=self.settings.scene_change_threshold, scan_fps=self.settings.scan_fps,
                              concept_times=concept_times, phash_distance=self.settings.phash_dedupe_distance,
                              max_frames=self.settings.max_frames_per_video)
        recs = materialize(v.stored_path, cands, self.work_dir / "frames", self.settings.frame_max_width)
        db.execute(delete(Frame).where(Frame.video_id == self.video_id))
        ok = 0
        for r in recs:
            if "error" in r:
                continue
            reasons = r["reasons"] + (["concept_times:" + ",".join(map(str, r["extra"]["concept_times"][:5]))]
                                      if r["extra"].get("concept_times") else [])
            db.add(Frame(video_id=self.video_id, timestamp_sec=round(r["t"], 3), path=r["path"], phash=r["phash"],
                         reason_selected=reasons, change_score=r["change_score"], width=r["width"], height=r["height"]))
            ok += 1
        info.update(selected=len(cands), stored=ok, failed=len(recs) - ok,
                    reasons=dict(Counter(x for r in recs for x in r["reasons"])))
        if ok == 0:
            raise RuntimeError("no frames could be extracted")

    def stage_vision(self, db: Session, info: dict) -> str | None:
        if self._audio_only(db):
            raise StageSkipped("audio-only ingest (transcript pass)")
        if self._media_missing(db) and not db.scalar(select(Frame.id).where(Frame.video_id == self.video_id).limit(1)):
            raise StageSkipped("no media and no frames")
        ocr = get_ocr_provider(self.settings)
        onto = load_ontology()
        info["provider"], info["model"] = f"{SCREEN_PROVIDER}+{ocr.name}", None
        frames = db.scalars(select(Frame).where(Frame.video_id == self.video_id).order_by(Frame.timestamp_sec)).all()
        fids = [f.id for f in frames]
        if fids:
            db.execute(delete(ConceptMention).where(ConceptMention.video_id == self.video_id, ConceptMention.ocr_id.is_not(None)))
            db.execute(delete(FrameClassification).where(FrameClassification.frame_id.in_(fids)))
            db.execute(delete(OCRResult).where(OCRResult.frame_id.in_(fids)))
            db.execute(delete(Detection).where(Detection.frame_id.in_(fids)))
        db.commit()
        n_fail, n_chart, labels, cached = 0, 0, Counter(), 0
        for f in frames:
            # one short transaction per frame: a failed frame rolls back only its own rows, and the
            # SQLite write lock is never held across slow OCR (other writers, e.g. the API, stay responsive)
            try:
                img = cv2.imread(f.path)
                if img is None:
                    raise RuntimeError("unreadable frame")
                key = make_key("ocr", _file_sha(Path(f.path)), ocr.name)
                raw = cache_get(db, key)
                if raw is None:
                    items = ocr.read(Path(f.path))
                    cache_put(db, key, "ocr", [i.to_json() for i in items])
                else:
                    cached += 1
                    items = [OCRItem(text=r["text"], bbox=tuple(r["bbox"]), confidence=r["confidence"]) for r in raw]
                sa = analyze_screen(img, items)
                labels[sa.label] += 1
                n_chart += int(sa.is_chart)
                main_cal = None
                if sa.panes:
                    main = max(sa.panes, key=lambda p: (p.bbox[2] - p.bbox[0]) * (p.bbox[3] - p.bbox[1]))
                    main_cal = main.calibration.to_json() if main.calibration else None
                db.add(FrameClassification(frame_id=f.id, label=sa.label, is_chart=sa.is_chart, confidence=sa.confidence,
                                           chart_bbox=list(sa.chart_bbox) if sa.chart_bbox else None,
                                           regions={**sa.regions, "panes": [p.to_json() for p in sa.panes]},
                                           scores=sa.scores, price_calibration=main_cal, provider=SCREEN_PROVIDER))
                label_rows = []
                for it, fld, val, pconf in sa.ocr_fields:
                    oid = new_id("ocr")
                    db.add(OCRResult(id=oid, frame_id=f.id, text=it.text, bbox=list(it.bbox), confidence=it.confidence,
                                     field=fld, parsed_value=val, provider=ocr.name))
                    if fld == "label" and it.confidence >= self.settings.min_ocr_confidence:
                        label_rows.append((oid, it, val))
                db.flush()  # OCR rows must exist before mentions reference them (no ORM relationship ordering)
                for oid, it, val in label_rows:
                        for c in val:
                            db.add(ConceptMention(video_id=self.video_id, ocr_id=oid, concept_key=c["concept"],
                                                  surface_text=c["surface"], time_sec=f.timestamp_sec, direction=c["direction"],
                                                  confidence=round(0.8 * it.confidence, 3), match_kind="ocr_label",
                                                  ontology_version=onto.version))
                ctx = DetectContext(sa)
                for det in all_detectors():
                    for d in det.detect(img, ctx):
                        db.add(Detection(frame_id=f.id, kind=d.kind, bbox=list(map(int, d.bbox)), confidence=d.confidence,
                                         attributes=d.attributes, provider=det.name))
                db.commit()
            except Exception as exc:  # noqa: BLE001 - per-frame isolation
                db.rollback()
                n_fail += 1
                self.log.warning("frame.failed", frame_id=f.id, error=repr(exc))
        info.update(frames=len(frames), chart_frames=n_chart, failed_frames=n_fail, labels=dict(labels), ocr_cache_hits=cached)
        return "PARTIAL" if n_fail and n_fail < len(frames) else None

    def stage_context(self, db: Session, info: dict) -> None:
        """Infer symbol / timeframe from OCR + transcript votes. User-provided metadata is never overwritten."""
        v = db.get(Video, self.video_id)
        fids = select(Frame.id).where(Frame.video_id == self.video_id)
        sym_votes: Counter = Counter()
        tf_votes: Counter = Counter()
        for o in db.scalars(select(OCRResult).where(OCRResult.frame_id.in_(fids), OCRResult.field.in_(["symbol", "timeframe"]))):
            if o.field == "symbol":
                sym_votes[o.parsed_value] += o.confidence
                for tf, _ in parse_timeframes(o.text):
                    tf_votes[tf] += 0.5 * o.confidence
            else:
                tf_votes[o.parsed_value] += 0.5 * o.confidence
        doc = self._doc(db)
        for sym, _ in parse_instruments(doc.text):
            sym_votes[sym] += 1.0
        tfs = parse_timeframes(doc.text)
        for tf, _ in tfs:
            tf_votes[tf] += 0.5
        inferred = {
            "symbol": sym_votes.most_common(1)[0][0] if sym_votes else None,
            "symbol_votes": dict(sym_votes.most_common(5)),
            "timeframe": tf_votes.most_common(1)[0][0] if tf_votes else None,
            "timeframe_votes": dict(tf_votes.most_common(5)),
            "method": "weighted votes: OCR symbol/timeframe fields (x OCR confidence) + transcript mentions",
        }
        v.meta = {**(v.meta or {}), "inferred": inferred}
        info.update(symbol=inferred["symbol"], timeframe=inferred["timeframe"])

    def _frame_evidence(self, db: Session) -> list[ev_mod.FrameEvidence]:
        frames = db.scalars(select(Frame).where(Frame.video_id == self.video_id).order_by(Frame.timestamp_sec)).all()
        out = []
        for f in frames:
            cl = db.scalar(select(FrameClassification).where(FrameClassification.frame_id == f.id))
            ocr_concepts = []
            for o in db.scalars(select(OCRResult).where(OCRResult.frame_id == f.id, OCRResult.field == "label")):
                for c in o.parsed_value or []:
                    ocr_concepts.append({**c, "ocr_id": o.id, "confidence": o.confidence})
            boxes = [{"det_id": d.id, "color": d.attributes.get("color"), "price_top": d.attributes.get("price_top"),
                      "price_bottom": d.attributes.get("price_bottom")}
                     for d in db.scalars(select(Detection).where(Detection.frame_id == f.id, Detection.kind == "zone_box"))]
            vlm = cache_get(db, make_key("vlm_frame", f.id))
            out.append(ev_mod.FrameEvidence(
                frame_id=f.id, t=f.timestamp_sec, is_chart=bool(cl and cl.is_chart), label=cl.label if cl else "unknown",
                chart_conf=cl.confidence if cl else 0.0, ocr_concepts=ocr_concepts, zone_boxes=boxes,
                calibrated=bool(cl and cl.price_calibration and cl.price_calibration.get("confidence", 0) >= 0.5), vlm=vlm))
        return out

    def stage_events(self, db: Session, info: dict) -> None:
        onto = load_ontology()
        v = db.get(Video, self.video_id)
        doc = self._doc(db)
        mentions = extract_mentions(doc.text)
        cands = ev_mod.extract_speaker_events(doc, mentions)
        frames = self._frame_evidence(db)
        inferred = (v.meta or {}).get("inferred", {})
        symbol = v.symbol or inferred.get("symbol")
        tf_mentions = [(doc.time_at(doc.text.find(s)), tf) for tf, s in parse_timeframes(doc.text)]
        vlm_cost, vlm_calls = 0.0, 0
        use_vlm = self.settings.vision_provider == "anthropic"
        vlm = None
        if use_vlm:
            from tvie.llm.claude import llm_available

            if llm_available(self.settings):
                from tvie.vision.vlm import ClaudeVision

                vlm = ClaudeVision()
                info["model"] = vlm.model
            else:
                info["vlm_note"] = "vision_provider=anthropic but no credentials; heuristic vision only"

        # derived rows for this video are rebuilt atomically
        old = [e.id for e in db.scalars(select(Event).where(Event.video_id == self.video_id, Event.origin == "video"))]
        if old:
            db.execute(delete(EvidenceLink).where(EvidenceLink.owner_type == "event", EvidenceLink.owner_id.in_(old)))
            db.execute(delete(Sequence).where(Sequence.video_id == self.video_id))
            db.execute(delete(Event).where(Event.id.in_(old)))
        mention_rows = {(cm.char_start, cm.concept_key): cm.id for cm in db.scalars(
            select(ConceptMention).where(ConceptMention.video_id == self.video_id, ConceptMention.ocr_id.is_(None)))}

        n = 0
        for c in cands:
            fr = ev_mod.pick_frame(frames, c.t)
            if vlm and fr and fr.is_chart and fr.vlm is None:
                try:
                    frame_row = db.get(Frame, fr.frame_id)
                    res = vlm.interpret(Path(frame_row.path), ev_mod.clean_quote(c.quote)[:500], [c.type])
                    fr.vlm = res.data
                    cache_put(db, make_key("vlm_frame", fr.frame_id), "vlm", res.data)
                    vlm_cost += res.est_cost_usd
                    vlm_calls += 1
                except Exception as exc:  # noqa: BLE001
                    self.log.warning("vlm.failed", error=repr(exc))
            visual, vscore, notes = ev_mod.visual_corroboration(c, fr)
            conf, breakdown = ev_mod.combine_confidence(c.term_conf, c.transcription_conf, vscore, bool(visual.get("contradiction")))
            if conf < self.settings.min_event_confidence:
                continue
            eid = new_id("evt")
            db.add(Event(
                id=eid, origin="video", video_id=self.video_id, timestamp_sec=round(c.t, 3), symbol=symbol,
                timeframe=ev_mod.timeframe_context(tf_mentions, c.t) or v.timeframe or inferred.get("timeframe"),
                session=ev_mod.session_context(mentions, doc, c.t), type=c.type, direction=c.direction,
                confidence=conf, confidence_breakdown={**breakdown, "notes": notes},
                sources=["transcript"] + (["chart_annotation"] if visual.get("annotation_matches_claim") else [])
                        + (["ai_interpretation"] if visual.get("ai_interpretation") else []),
                speaker_claim={"quote": ev_mod.clean_quote(c.quote), "phrases": sorted({m.surface for m in c.mentions}),
                               "concept": c.type, "direction": c.direction},
                visual_observation=visual, attributes=c.attributes, ontology_version=onto.version, extractor=ev_mod.EXTRACTOR,
            ))
            for sid in c.segment_ids:
                db.add(EvidenceLink(owner_type="event", owner_id=eid, evidence_type="segment", evidence_id=sid, role="speaker_claim"))
            for m in c.mentions:
                mid = mention_rows.get((m.start, m.concept_key))
                if mid:
                    db.add(EvidenceLink(owner_type="event", owner_id=eid, evidence_type="mention", evidence_id=mid, role="speaker_claim"))
            if fr:
                db.add(EvidenceLink(owner_type="event", owner_id=eid, evidence_type="frame", evidence_id=fr.frame_id, role="visual",
                                    weight=vscore))
                for oc in fr.ocr_concepts:
                    if oc["concept"] in ev_mod.OCR_LABEL_MATCH.get(c.type, {c.type}):
                        db.add(EvidenceLink(owner_type="event", owner_id=eid, evidence_type="ocr", evidence_id=oc["ocr_id"], role="visual"))
                for b in visual.get("zone_boxes", []):
                    db.add(EvidenceLink(owner_type="event", owner_id=eid, evidence_type="detection", evidence_id=b["det_id"], role="visual"))
            n += 1
        info.update(candidates=len(cands), events=n, vlm_calls=vlm_calls, cost=round(vlm_cost, 6))

    def stage_sequences(self, db: Session, info: dict) -> None:
        onto = load_ontology()
        core = set(onto.sequence_core_types)
        db.execute(delete(Sequence).where(Sequence.video_id == self.video_id))
        evs = [e for e in db.scalars(select(Event).where(Event.video_id == self.video_id, Event.origin == "video")
                                     .order_by(Event.timestamp_sec)) if e.type in core]
        chains: list[list[Event]] = []
        for e in evs:
            e.parent_event_id = None
            if chains and e.timestamp_sec - chains[-1][-1].timestamp_sec <= SEQUENCE_GAP_SEC:
                e.parent_event_id = chains[-1][-1].id
                chains[-1].append(e)
            else:
                chains.append([e])
        n = 0
        for ch in chains:
            if len(ch) < 2:
                continue
            sig = ">".join(f"{e.type}{':' + e.direction if e.direction else ''}" for e in ch)
            db.add(Sequence(video_id=self.video_id, origin="video", signature=sig, event_ids=[e.id for e in ch],
                            timings=[round(b.timestamp_sec - a.timestamp_sec, 2) for a, b in zip(ch, ch[1:])],
                            timing_unit="sec", start_sec=ch[0].timestamp_sec, end_sec=ch[-1].timestamp_sec,
                            confidence=round(min(e.confidence for e in ch), 3)))
            n += 1
        info.update(events=len(evs), sequences=n)

    def stage_claims(self, db: Session, info: dict) -> None:
        doc = self._doc(db)
        mentions = extract_mentions(doc.text)
        old = [c.id for c in db.scalars(select(Claim).where(Claim.video_id == self.video_id))]
        if old:
            db.execute(delete(EvidenceLink).where(EvidenceLink.owner_type == "claim", EvidenceLink.owner_id.in_(old)))
            db.execute(delete(Setup).where(Setup.video_id == self.video_id))
            db.execute(delete(Claim).where(Claim.id.in_(old)))
        cands = claims_mod.extract_claims(doc, mentions)
        extractor = claims_mod.EXTRACTOR
        if self.settings.llm_provider == "anthropic":
            from tvie.llm.claude import llm_available

            if llm_available(self.settings):
                llm_cands, cost = claims_mod.extract_claims_llm(doc)
                cands += llm_cands
                info["cost"] = cost
                info["model"] = self.settings.anthropic_model
                extractor = "rule_v1+llm"
        mention_rows = {(cm.char_start, cm.concept_key): cm.id for cm in db.scalars(
            select(ConceptMention).where(ConceptMention.video_id == self.video_id, ConceptMention.ocr_id.is_(None)))}
        for c in cands:
            cid = new_id("clm")
            db.add(Claim(id=cid, video_id=self.video_id, start_sec=c.start_sec, end_sec=c.end_sec, quote=c.quote,
                         claim_type=c.claim_type, conditions=c.conditions, expectation=c.expectation,
                         normalized_rule=c.normalized_rule, confidence=c.confidence,
                         extractor=extractor if not c.mention_idx else claims_mod.EXTRACTOR))
            for sid in c.segment_ids:
                db.add(EvidenceLink(owner_type="claim", owner_id=cid, evidence_type="segment", evidence_id=sid, role="speaker_claim"))
            for i in c.mention_idx:
                m = mentions[i]
                mid = mention_rows.get((m.start, m.concept_key))
                if mid:
                    db.add(EvidenceLink(owner_type="claim", owner_id=cid, evidence_type="mention", evidence_id=mid))
        info.update(claims=len(cands), types=dict(Counter(c.claim_type for c in cands)))

    def stage_setups(self, db: Session, info: dict) -> None:
        db.execute(delete(Setup).where(Setup.video_id == self.video_id))
        n_claim = n_seq = 0
        from tvie.review.service import effective

        for c in db.scalars(select(Claim).where(Claim.video_id == self.video_id)):
            if c.review_status == "HUMAN_REJECTED":
                continue
            ce = effective(db, "claim", c)  # human corrections (if any) override AI conditions/expectation
            s = setup_from_parts(ce["conditions"], ce["expectation"])
            vals = (c.normalized_rule or {}).get("values") or extract_values(c.quote)
            if vals.get("n_values"):
                s["values"] = vals            # stated numbers / times / roles travel with the setup to the rule compiler
            if setup_is_meaningful(s):
                db.add(Setup(video_id=self.video_id, claim_id=c.id, direction=s["direction"], setup=s,
                             confidence=round(c.confidence * (0.9 if s["direction"] else 0.6), 3)))
                n_claim += 1
        for sq in db.scalars(select(Sequence).where(Sequence.video_id == self.video_id)):
            evs = [{"type": e.type, "direction": e.direction} for e in (db.get(Event, i) for i in sq.event_ids) if e]
            if not sequence_is_setup(evs):
                continue  # order of commentary, not a narrated setup
            s = setup_from_sequence(evs)
            if setup_is_meaningful(s):
                db.add(Setup(video_id=self.video_id, sequence_id=sq.id, direction=s["direction"], setup=s,
                             confidence=round(sq.confidence * 0.8, 3)))
                n_seq += 1
        n_proc = 0
        v = db.get(Video, self.video_id)
        if (v.meta or {}).get("kind") == "web":       # written articles: assemble recipes (audit R2-3)
            from tvie.knowledge.procedures import assemble

            segs = [{"id": g.id, "text": g.text} for g in db.scalars(select(TranscriptSegment)
                    .where(TranscriptSegment.video_id == self.video_id).order_by(TranscriptSegment.idx))]
            for s in assemble(segs, v.title or ""):
                db.add(Setup(video_id=self.video_id, direction=s["direction"], setup=s,
                             confidence=0.6 if s["direction"] else 0.4))
                n_proc += 1
        info.update(from_claims=n_claim, from_sequences=n_seq, from_procedures=n_proc)

    def stage_hypotheses(self, db: Session, info: dict) -> None:
        from tvie.hypotheses.service import regenerate_hypotheses

        info.update(regenerate_hypotheses(db))


def process_video(video_id: str, stages: list[str] | None = None) -> str:
    return VideoPipeline(video_id, stages=stages).run()


def delete_media(video_id: str) -> int:
    """Remove the downloaded source + extracted WAV after processing (transcript, frames and all derived
    records are kept; the transcript is also cached). Returns bytes freed."""
    from tvie.config import get_settings

    freed = 0
    with SessionLocal() as db:
        v = db.get(Video, video_id)
        if v is None:
            return 0
        if v.status != "COMPLETED":
            # never delete evidence after failed or partial processing (it must stay re-processable)
            log = get_logger("tvie.pipeline", video_id=video_id)
            log.warning("media.kept", status=v.status, reason="processing not COMPLETED")
            return 0
        n_seg = db.scalar(select(func.count()).select_from(TranscriptSegment).where(TranscriptSegment.video_id == video_id)) or 0
        if v.has_audio and n_seg == 0:
            get_logger("tvie.pipeline", video_id=video_id).warning("media.kept", reason="audio but no transcript (R1-A8)")
            return 0
        for p in [Path(v.stored_path), get_settings().videos_dir / video_id / "audio.wav"]:
            if p.exists():
                freed += p.stat().st_size
                p.unlink()
        v.meta = {**(v.meta or {}), "media_deleted": True}
        db.commit()
    return freed
