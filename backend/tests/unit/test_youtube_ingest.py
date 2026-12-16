"""URL ingest orchestration with yt-dlp mocked (no network in unit tests)."""
import shutil
from pathlib import Path

import pytest

from tvie.db.models import Video
from tvie.db.session import SessionLocal
from tvie.video import youtube
from tvie.video.youtube import Entry

ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture
def small_video(tmp_path):
    """Generate a 2-second test clip with the bundled FFmpeg (TEST FIXTURE)."""
    from tvie.video.ffmpeg import run_ffmpeg

    p = tmp_path / "clip.mp4"
    run_ffmpeg(["-y", "-f", "lavfi", "-i", "testsrc=size=320x240:rate=10", "-f", "lavfi", "-i", "sine=frequency=440",
                "-t", "2", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(p)])
    return p


def test_ingest_url_dedupes_skips_long_and_isolates_failures(monkeypatch, small_video):
    entries = [Entry("vidA", "https://youtu.be/vidA", "A", "chan", 120), Entry("vidLong", "https://youtu.be/L", "Long", "chan", 99999),
               Entry("vidBad", "https://youtu.be/bad", "Bad", "chan", 60)]
    monkeypatch.setattr(youtube, "resolve", lambda url, limit: entries)

    def fake_download(e, out_dir, max_height=1080, audio_only=False):
        if e.id == "vidBad":
            raise RuntimeError("HTTP 403")
        dst = out_dir / f"{e.id}.mp4"
        shutil.copy(small_video, dst)
        return dst, {"platform": "Youtube", "platform_id": e.id, "url": e.url, "channel": "chan", "title": e.title,
                     "upload_date": "20260101"}

    monkeypatch.setattr(youtube, "download", fake_download)
    with SessionLocal() as db:
        res = youtube.ingest_url(db, "https://www.youtube.com/@chan", limit=10, symbol="XAUUSD", max_minutes=180,
                                 sleep=lambda s: None)
        st = {r["platform_id"]: r["status"] for r in res}
        assert st == {"vidA": "ingested", "vidLong": "skipped", "vidBad": "failed"}
        v = db.get(Video, next(r["video_id"] for r in res if r["platform_id"] == "vidA"))
        assert v.creator == "chan" and v.source == "https://youtu.be/vidA" and v.meta["platform_id"] == "vidA"
        assert v.symbol == "XAUUSD"
        # second run: already-ingested video is recognised BEFORE downloading
        calls = []
        monkeypatch.setattr(youtube, "download", lambda *a, **k: calls.append(1) or fake_download(*a, **k))
        res2 = youtube.ingest_url(db, "https://www.youtube.com/@chan", limit=10, max_minutes=180, sleep=lambda s: None)
        assert {r["platform_id"]: r["status"] for r in res2}["vidA"] == "duplicate"
        assert len(calls) == 1  # only the failing one was retried


def test_url_endpoint_validates_input():
    from fastapi.testclient import TestClient

    from tvie.api.main import app

    c = TestClient(app)
    assert c.post("/api/videos/url", json={"url": "file:///etc/passwd"}).status_code == 400
    assert c.post("/api/videos/url", json={"url": "https://youtu.be/x", "limit": 0}).status_code == 400


def test_collection_entries_are_detected_not_downloaded():
    pytest.importorskip("yt_dlp", reason="optional extra: pip install -e '.[youtube]'")
    from tvie.video.youtube import URLIngestError, _is_collection, download

    assert _is_collection({"_type": "url", "ie_key": "YoutubeTab", "url": "https://www.youtube.com/playlist?list=PL1"})
    assert not _is_collection({"_type": "url", "ie_key": "Youtube", "url": "https://www.youtube.com/watch?v=abc"})
    with pytest.raises(URLIngestError):
        download(Entry("PL1", "https://www.youtube.com/playlist?list=PL1", "pl", None, None), Path("/tmp"))


@pytest.mark.slow
def test_real_download_of_tiny_public_video(tmp_path):
    """Hits the network: catches bugs that the mocked tests above cannot (e.g. in download())."""
    pytest.importorskip("yt_dlp")
    from tvie.video.ffmpeg import probe
    from tvie.video.youtube import download, resolve

    e = resolve("https://www.youtube.com/watch?v=jNQXAC9IVRw", 1)[0]  # 19 s
    p, meta = download(e, tmp_path)
    assert p.exists() and probe(p).has_audio and meta["platform_id"] == "jNQXAC9IVRw"



def test_audio_only_ingest_skips_visual_stages(tmp_path):
    """Transcript pass: an audio file is accepted only with allow_audio_only, and frames/vision are SKIPPED."""
    from tvie.pipeline.orchestrator import process_video
    from tvie.video.ffmpeg import run_ffmpeg
    from tvie.video.ingest import IngestError, ingest_video

    a = tmp_path / "talk.m4a"
    run_ffmpeg(["-y", "-f", "lavfi", "-i", "sine=frequency=300", "-t", "2", "-c:a", "aac", str(a)])
    with SessionLocal() as db:
        with pytest.raises(IngestError):
            ingest_video(db, a)
        v = ingest_video(db, a, allow_audio_only=True).video
        assert v.meta["media"] == "audio_only" and v.width is None
    status = process_video(v.id)
    with SessionLocal() as db:
        st = db.get(Video, v.id).stage_status
    assert st["frames"] == "SKIPPED" and st["vision"] == "SKIPPED" and status in ("COMPLETED", "PARTIAL")


def test_silent_videos_are_skipped(monkeypatch):
    monkeypatch.setattr(youtube, "resolve", lambda url, limit: [Entry("s1", "https://youtu.be/s1", "Trade [Silent]", "c", 60)])
    monkeypatch.setattr(youtube, "download", lambda *a, **k: (_ for _ in ()).throw(AssertionError("must not download")))
    with SessionLocal() as db:
        assert youtube.ingest_url(db, "https://x", limit=5)[0]["status"] == "skipped"



def test_bot_check_backs_off_then_stops_cleanly(monkeypatch):
    entries = [Entry(f"b{i}", f"https://youtu.be/b{i}", f"v{i}", "c", 60) for i in range(5)]
    monkeypatch.setattr(youtube, "resolve", lambda url, limit: entries)
    calls = []

    def blocked(e, *a, **k):
        calls.append(e.id)
        raise RuntimeError("ERROR: [youtube] x: Sign in to confirm you\u2019re not a bot. Use --cookies-from-browser")

    monkeypatch.setattr(youtube, "download", blocked)
    slept = []
    with SessionLocal() as db:
        res = youtube.ingest_url(db, "https://x", limit=5, sleep=slept.append, bot_backoff_min=(1, 2))
    st = [r["status"] for r in res]
    assert st == ["blocked", "not_attempted", "not_attempted", "not_attempted", "not_attempted"]
    assert calls == ["b0", "b0", "b0"]          # retried the same video, never hammered the others
    assert slept == [60, 120]                   # backed off before giving up



def test_media_is_never_deleted_after_partial_processing(tmp_path):
    from tvie.pipeline.orchestrator import delete_media
    from tvie.video.ffmpeg import run_ffmpeg
    from tvie.video.ingest import ingest_video

    a = tmp_path / "x.m4a"
    run_ffmpeg(["-y", "-f", "lavfi", "-i", "sine=frequency=200", "-t", "1", "-c:a", "aac", str(a)])
    with SessionLocal() as db:
        v = ingest_video(db, a, allow_audio_only=True).video
        v.status = "PARTIAL"
        db.commit()
        path = Path(v.stored_path)
    assert delete_media(v.id) == 0 and path.exists()
