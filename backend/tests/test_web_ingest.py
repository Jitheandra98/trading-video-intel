import httpx

from tvie.web.ingest import Polite, Site, paragraphs, relevant

ROBOTS = "User-agent: *\nDisallow: /private/\n\nUser-agent: ClaudeBot\nDisallow: /no-ai/\n"


def _client(robots_status=200, robots=ROBOTS):
    calls = []

    def handler(req: httpx.Request):
        calls.append(req.url.path)
        if req.url.path == "/robots.txt":
            return httpx.Response(robots_status, text=robots)
        return httpx.Response(200, text="<html>ok</html>", headers={"content-type": "text/html"})
    return httpx.Client(transport=httpx.MockTransport(handler)), calls


def test_robots_and_ai_agent_rules_are_obeyed():
    c, calls = _client()
    pol = Polite(c, min_delay=0, sleep=lambda s: None)
    assert pol.allowed("https://x.com/ict/order-block")
    assert not pol.allowed("https://x.com/private/a")
    assert not pol.allowed("https://x.com/no-ai/a")          # AI-agent disallow applies to us too
    assert pol.get("https://x.com/private/a") is None
    assert "/private/a" not in calls


def test_forbidden_robots_means_no_crawl():
    c, calls = _client(robots_status=403)
    pol = Polite(c, min_delay=0, sleep=lambda s: None)
    assert pol.get("https://y.com/anything") is None
    assert calls == ["/robots.txt"]


def test_rate_limit_waits_between_requests():
    c, _ = _client()
    waits = []
    pol = Polite(c, min_delay=5, sleep=waits.append)
    pol.get("https://x.com/a")
    pol.get("https://x.com/b")
    assert len(waits) == 2 and all(w > 4 for w in waits)


def test_relevant_filter_and_paragraph_split():
    s = Site("x.com", [], r"order-block")
    urls = ["https://x.com/order-block-guide", "https://x.com/tag/order-block", "https://z.com/order-block", "https://x.com/news"]
    assert relevant(s, urls) == ["https://x.com/order-block-guide"]
    long = " ".join(["Price swept the low and displaced higher."] * 30)
    assert all(len(p.split()) <= 60 for p in paragraphs(long))
