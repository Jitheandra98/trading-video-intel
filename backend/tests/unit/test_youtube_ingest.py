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

    def fake_download(e, out_dir, max_height=1080):
        if e.id == "vidBad":
            raise RuntimeError("HTTP 403")
        dst = out_dir / f"{e.id}.mp4"
        shutil.copy(small_video, dst)
        return dst, {"platform": "Youtube", "platform_id": e.id, "url": e.url, "channel": "chan", "title": e.title,
                     "upload_date": "20260101"}

    monkeypatch.setattr(youtube, "download", fake_download)
    with SessionLocal() as db:
        res = youtube.ingest_url(db, "https://www.youtube.com/@chan", limit=10, symbol="XAUUSD", max_minutes=180)
        st = {r["platform_id"]: r["status"] for r in res}
        assert st == {"vidA": "ingested", "vidLong": "skipped", "vidBad": "failed"}
        v = db.get(Video, next(r["video_id"] for r in res if r["platform_id"] == "vidA"))
        assert v.creator == "chan" and v.source == "https://youtu.be/vidA" and v.meta["platform_id"] == "vidA"
        assert v.symbol == "XAUUSD"
        # second run: already-ingested video is recognised BEFORE downloading
        calls = []
        monkeypatch.setattr(youtube, "download", lambda *a, **k: calls.append(1) or fake_download(*a, **k))
        res2 = youtube.ingest_url(db, "https://www.youtube.com/@chan", limit=10, max_minutes=180)
        assert {r["platform_id"]: r["status"] for r in res2}["vidA"] == "duplicate"
        assert len(calls) == 1  # only the failing one was retried


def test_url_endpoint_validates_input():
    from fastapi.testclient import TestClient

    from tvie.api.main import app

    c = TestClient(app)
    assert c.post("/api/videos/url", json={"url": "file:///etc/passwd"}).status_code == 400
    assert c.post("/api/videos/url", json={"url": "https://youtu.be/x", "limit": 0}).status_code == 400


def test_collection_entries_are_detected_not_downloaded():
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
