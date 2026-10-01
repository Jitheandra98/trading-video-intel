"""Polite web-page ingestion: public trading pages and paper abstracts -> the same claim/hypothesis pipeline as videos.

Rules (charter: "Do not bypass access controls or website restrictions"):
* robots.txt is fetched with our own user agent and obeyed; 401/403/5xx on robots.txt means "do not crawl".
* A site that disallows common AI crawlers (ClaudeBot, anthropic-ai, GPTBot, CCBot) for a path is treated as
  disallowing us too.
* At least MIN_DELAY seconds between requests to one host (or the site's Crawl-delay if larger).
* Discovery uses the site's published sitemaps, not link-following through the whole site.
* Only public pages; no logins, paywalls or CAPTCHAs. Text is stored for private research with its source URL.

A web document is stored as a `Video` row with meta.kind = "web" | "paper" and no media: each paragraph becomes a
transcript segment (start_sec = paragraph number × 10, a pseudo-time used only for ordering).
"""
from __future__ import annotations

import hashlib
import re
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable
from urllib.parse import quote, urlparse
from urllib.robotparser import RobotFileParser

import httpx
from sqlalchemy import select

from tvie.config import get_settings
from tvie.db.models import TranscriptSegment, Video
from tvie.db.session import SessionLocal
from tvie.log import get_logger
from tvie.ontology.normalizer import extract_mentions, normalize_text

log = get_logger("tvie.web")
UA = "TVIE-research/0.1 (personal non-commercial research; obeys robots.txt)"
AI_AGENTS = ("ClaudeBot", "anthropic-ai", "Claude-Web", "GPTBot", "CCBot")
MIN_DELAY = 5.0
MAX_BYTES = 3_000_000
MAX_SEG_WORDS = 60


@dataclass
class Site:
    host: str
    sitemaps: list[str]
    include: str                       # regex on URL path: which pages are about trading concepts
    exclude: str = r"/(tag|category|author|page|cart|account|login|wp-)"
    max_pages: int = 150
    kind: str = "web"


# Seed sites: robots.txt checked 2026-10-01 (allowed for generic agents, no AI-agent disallow on these paths).
# innercircletrader.net allows in robots.txt but its firewall returns 403 to our honest user agent -> not used
# (we never disguise the user agent). babypips.com returns 403 on robots.txt -> not crawled.
SITES = [
    Site("www.fluxcharts.com", ["https://www.fluxcharts.com/sitemap.xml"], r"^/articles/[^/]+"),
    Site("tradingfinder.com", ["https://tradingfinder.com/sitemap.xml"],
         r"^/education/[^/]+/[^/]*(ict|smc|smart-money|order-block|fair-value|fvg|liquidity|breaker|mitigation|"
         r"market-structure|choch|bos|inversion|imbalance|supply|demand|sweep|scalp|day-trading|price-action|"
         r"kill-zone|killzone|silver-bullet|turtle-soup|power-of-three|amd|premium|discount|ote|judas|displacement)"),
]


class Polite:
    """robots.txt + per-host rate limit."""

    def __init__(self, client: httpx.Client, min_delay: float = MIN_DELAY, sleep: Callable[[float], None] = time.sleep):
        self.c, self.min_delay, self.sleep = client, min_delay, sleep
        self.robots: dict[str, RobotFileParser | None] = {}
        self.last: dict[str, float] = {}

    def _robots(self, url: str) -> RobotFileParser | None:
        p = urlparse(url)
        host = p.netloc
        if host not in self.robots:
            rp = RobotFileParser()
            try:
                r = self.c.get(f"{p.scheme}://{host}/robots.txt", follow_redirects=True)
                if r.status_code in (401, 403) or r.status_code >= 500:
                    rp.disallow_all = True
                elif r.status_code >= 400:
                    rp.allow_all = True
                else:
                    rp.parse(r.text.splitlines())
            except httpx.HTTPError:
                rp.disallow_all = True
            self.robots[host] = rp
            self.last[host] = time.monotonic()
        return self.robots[host]

    def allowed(self, url: str) -> bool:
        rp = self._robots(url)
        return bool(rp.can_fetch(UA, url) and all(rp.can_fetch(a, url) for a in AI_AGENTS))

    def get(self, url: str) -> httpx.Response | None:
        if not self.allowed(url):
            log.info("web.robots_disallow", url=url)
            return None
        host = urlparse(url).netloc
        rp = self.robots[host]
        delay = max(self.min_delay, float(rp.crawl_delay(UA) or 0) if rp else 0)
        wait = self.last.get(host, 0) + delay - time.monotonic()
        if wait > 0:
            self.sleep(wait)
        try:
            r = self.c.get(url, follow_redirects=True)
        finally:
            self.last[host] = time.monotonic()
        if str(r.url) != url and not self.allowed(str(r.url)):
            return None
        return r


def client() -> httpx.Client:
    return httpx.Client(headers={"User-Agent": UA, "Accept-Language": "en"}, timeout=25)


# ------------------------------------------------------------------ discovery


def sitemap_urls(pol: Polite, site: Site, limit: int = 20000) -> list[str]:
    todo, seen, out = list(site.sitemaps), set(), []
    while todo and len(out) < limit:
        sm = todo.pop(0)
        if sm in seen:
            continue
        seen.add(sm)
        r = pol.get(sm)
        if r is None or r.status_code != 200:
            continue
        try:
            root = ET.fromstring(r.content)
        except ET.ParseError:
            continue
        locs = [e.text.strip() for e in root.iter() if e.tag.endswith("loc") and e.text]
        if root.tag.endswith("sitemapindex"):
            todo.extend(locs)
        else:
            out.extend(locs)
    return out


def relevant(site: Site, urls: list[str]) -> list[str]:
    inc, exc = re.compile(site.include, re.I), re.compile(site.exclude, re.I)
    seen, out = set(), []
    for u in urls:
        p = urlparse(u)
        if p.netloc != site.host or exc.search(p.path) or not inc.search(p.path) or u in seen:
            continue
        seen.add(u)
        out.append(u)
    return out


# ------------------------------------------------------------------ storage


def paragraphs(text: str) -> list[str]:
    out = []
    for para in (x.strip() for x in re.split(r"\n+", text)):
        if len(para) < 3:
            continue
        words = para.split()
        if len(words) <= MAX_SEG_WORDS:
            out.append(para)
            continue
        cur: list[str] = []
        for sent in re.split(r"(?<=[.!?])\s+", para):
            if cur and len(" ".join(cur).split()) + len(sent.split()) > MAX_SEG_WORDS:
                out.append(" ".join(cur))
                cur = []
            cur.append(sent)
        if cur:
            out.append(" ".join(cur))
    return out


@dataclass
class StoreResult:
    status: str                   # stored | duplicate | irrelevant | empty
    video_id: str | None = None
    mentions: int = 0
    info: dict = field(default_factory=dict)


def store_document(url: str, title: str, text: str, *, kind: str, creator: str | None, min_mentions: int,
                   extra_meta: dict | None = None) -> StoreResult:
    text = text.strip()
    if len(text.split()) < 80:
        return StoreResult("empty")
    n_mentions = len(extract_mentions(text))
    if n_mentions < min_mentions:
        return StoreResult("irrelevant", mentions=n_mentions)
    sha = hashlib.sha256(text.encode()).hexdigest()
    with SessionLocal() as db:
        dup = db.scalar(select(Video.id).where((Video.source == url) | (Video.sha256 == sha)).limit(1))
        if dup:
            return StoreResult("duplicate", dup, n_mentions)
        d = get_settings().path("web", urlparse(url).netloc)
        path = d / f"{sha[:24]}.txt"
        path.write_text(f"{title}\n{url}\n\n{text}", encoding="utf-8")
        segs = paragraphs(text)
        v = Video(filename=(title or url)[:200], stored_path=str(path), sha256=sha, size_bytes=len(text.encode()),
                  duration_sec=float(len(segs) * 10), has_audio=False, source=url, creator=creator, title=title[:500],
                  status="QUEUED",
                  meta={"kind": kind, "media": "audio_only", "url": url, "fetched_at": datetime.now(timezone.utc).isoformat(),
                        "note": "public page, robots.txt allowed; stored for private research", **(extra_meta or {})})
        db.add(v)
        db.flush()
        for i, s in enumerate(segs):
            db.add(TranscriptSegment(video_id=v.id, idx=i, start_sec=i * 10.0, end_sec=i * 10.0 + 10.0, text=s,
                                     normalized_text=normalize_text(s), confidence=1.0, no_speech_prob=0.0,
                                     words=None, provider="web", model="trafilatura"))
        db.commit()
        return StoreResult("stored", v.id, n_mentions, {"segments": len(segs)})


def extract(html: str, url: str) -> tuple[str, str]:
    import trafilatura

    text = trafilatura.extract(html, url=url, include_comments=False, include_tables=True, favor_precision=True) or ""
    meta = trafilatura.extract_metadata(html, default_url=url)
    return (meta.title if meta and meta.title else url), text


def fetch_page(pol: Polite, url: str, *, min_mentions: int = 5, kind: str = "web") -> StoreResult:
    r = pol.get(url)
    if r is None:
        return StoreResult("robots_disallow")
    if r.status_code != 200 or "html" not in r.headers.get("content-type", "") or len(r.content) > MAX_BYTES:
        return StoreResult(f"http_{r.status_code}")
    title, text = extract(r.text, str(r.url))
    return store_document(str(r.url), title, text, kind=kind, creator=urlparse(str(r.url)).netloc, min_mentions=min_mentions)


# ------------------------------------------------------------------ arXiv (official API, 3 s between calls)

ARXIV_QUERIES = [
    'cat:q-fin.TR AND (abs:intraday OR abs:"high frequency" OR abs:scalping)',
    'cat:q-fin.TR AND (abs:"technical analysis" OR abs:"trading rule" OR abs:"trading strategy")',
    '(cat:q-fin.TR OR cat:q-fin.ST) AND (abs:gold OR abs:"precious metal")',
    '(cat:q-fin.TR OR cat:q-fin.ST) AND (abs:"order flow" OR abs:liquidity OR abs:"stop loss" OR abs:"price impact")',
    '(cat:q-fin.TR OR cat:q-fin.ST) AND (abs:"support and resistance" OR abs:"chart pattern" OR abs:breakout)',
    '(cat:q-fin.TR OR cat:q-fin.ST) AND (abs:"backtest overfitting" OR abs:"data snooping" OR abs:"multiple testing")',
]
ATOM = "{http://www.w3.org/2005/Atom}"


def arxiv(max_per_query: int = 100, sleep: Callable[[float], None] = time.sleep,
          progress: Callable[[str, StoreResult], None] | None = None) -> dict[str, int]:
    counts: dict[str, int] = {}
    with client() as c:
        for q in ARXIV_QUERIES:
            url = (f"https://export.arxiv.org/api/query?search_query={quote(q)}&start=0&max_results={max_per_query}"
                   "&sortBy=relevance")
            r = c.get(url)
            sleep(3.0)
            if r.status_code != 200:
                counts[f"http_{r.status_code}"] = counts.get(f"http_{r.status_code}", 0) + 1
                continue
            for e in ET.fromstring(r.content).iter(f"{ATOM}entry"):
                link = (e.findtext(f"{ATOM}id") or "").strip()
                title = " ".join((e.findtext(f"{ATOM}title") or "").split())
                abstract = " ".join((e.findtext(f"{ATOM}summary") or "").split())
                authors = ", ".join(a.findtext(f"{ATOM}name") or "" for a in e.iter(f"{ATOM}author"))[:250]
                res = store_document(link, title, f"{title}.\n{abstract}", kind="paper", creator=authors, min_mentions=0,
                                     extra_meta={"published": e.findtext(f"{ATOM}published"), "query": q,
                                                 "note": "arXiv abstract via official API"})
                counts[res.status] = counts.get(res.status, 0) + 1
                if progress:
                    progress(link, res)
    return counts


# ------------------------------------------------------------------ driver


def crawl_sites(sites: list[Site] | None = None, max_pages: int | None = None, min_mentions: int = 5,
                progress: Callable[[str, StoreResult], None] | None = None) -> dict[str, dict[str, int]]:
    out: dict[str, dict[str, int]] = {}
    with client() as c:
        pol = Polite(c)
        for site in sites or SITES:
            counts: dict[str, int] = {}
            urls = relevant(site, sitemap_urls(pol, site))
            log.info("web.site", host=site.host, candidates=len(urls))
            with SessionLocal() as db:
                known = set(db.scalars(select(Video.source).where(Video.source.like(f"%{site.host}%"))))
            stored = 0
            for u in urls:
                if stored >= (max_pages or site.max_pages):
                    break
                if u in known:
                    counts["known"] = counts.get("known", 0) + 1
                    continue
                try:
                    res = fetch_page(pol, u, min_mentions=min_mentions, kind=site.kind)
                except httpx.HTTPError as exc:
                    res = StoreResult("error", info={"error": repr(exc)})
                counts[res.status] = counts.get(res.status, 0) + 1
                stored += res.status == "stored"
                if progress:
                    progress(u, res)
            out[site.host] = counts
    return out


def process_documents(video_ids: list[str]) -> dict[str, str]:
    """Run the text stages for stored documents, then regenerate hypotheses once."""
    from tvie.hypotheses.service import regenerate_hypotheses
    from tvie.pipeline.orchestrator import STAGES, VideoPipeline

    stages = [s for s in STAGES if s not in ("audio", "transcribe", "frames", "vision", "hypotheses")]
    res = {vid: VideoPipeline(vid, stages=stages).run() for vid in video_ids}
    with SessionLocal() as db:
        regenerate_hypotheses(db)
        db.commit()
    return res
