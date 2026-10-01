"""Public-domain trading books (US public domain: published 1930 or earlier) and books the owner provides locally.

Never fetches from piracy sources. Remote books come only from Project Gutenberg (plain-text files) and Internet
Archive library scans whose original edition is in the public domain; later material in a reprint (new
introductions, commentary) is cut with `start`/`end` markers.
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass
from pathlib import Path

from tvie.web.ingest import StoreResult, client, store_document


@dataclass
class Book:
    key: str                 # "gutenberg:<id>" or "ia:<identifier>/<file>"
    title: str
    author: str
    year: int
    start: str | None = None  # regex: keep text from the first match (drops front matter / modern introductions)
    end: str | None = None    # regex: drop text from the first match


BOOKS = [
    Book("ia:studiesintaperea00wyckrich/studiesintaperea00wyckrich_djvu.txt", "Studies in Tape Reading", "Richard D. Wyckoff (Rollo Tape)", 1910),
    Book("ia:cu31924031269552/cu31924031269552_djvu.txt", "How I Trade and Invest in Stocks and Bonds", "Richard D. Wyckoff", 1922),
    Book("ia:stockmarketbarom00hamirich/stockmarketbarom00hamirich_djvu.txt", "The Stock Market Barometer (Dow theory)", "William Peter Hamilton", 1922),
    Book("ia:abcofstockspecul00nelsiala/abcofstockspecul00nelsiala_djvu.txt", "The ABC of Stock Speculation", "S. A. Nelson", 1902),
    Book("ia:in.ernet.dli.2015.166248/2015.166248.Truth-Of-The-Stock-Tape-Study-Of-The-Stock-And-Commodity-Markets-With-Charts-And-Rules-For-Successful-Trading-And-Investing_djvu.txt",
         "Truth of the Stock Tape", "W. D. Gann", 1923),
    # 1964 reprint scan: the 1923 text is public domain, the new introduction is not -> start at chapter I
    Book("ia:reminiscencesofs0000edwi/reminiscencesofs0000edwi_djvu.txt", "Reminiscences of a Stock Operator", "Edwin Lefevre", 1923,
         start=r"\n\s*(CHAPTER|Chapter) I\b"),
    Book("gutenberg:75570", "Psychology of the Stock Market", "G. C. Selden", 1912),
    Book("gutenberg:26841", "Successful Stock Speculation", "John James Butler", 1922),
    Book("gutenberg:73647", "The Psychology of Speculation", "Henry Howard Harper", 1926),
    Book("gutenberg:59518", "The Theory of Stock Exchange Speculation", "Arthur Crump", 1874),
    Book("gutenberg:75687", "The Cycles of Speculation", "Thomas Gibson", 1907),
    Book("gutenberg:60082", "The Stock Exchange from Within", "William C. Van Antwerp", 1913),
    Book("gutenberg:70377", "Fifty Years in Wall Street", "Henry Clews", 1908),
    Book("gutenberg:59042", "The Stock Exchange", "Charles Duguid", 1904),
    Book("gutenberg:73648", "After the Stock Market Crash of November 1929", "Henry Howard Harper", 1930),
    Book("gutenberg:44052", "Profitable Stock Exchange Investments", "Henry Voorce Brandenburg & Co.", 1910),
    Book("gutenberg:7361", "A Brief History of Panics in the United States", "Clement Juglar", 1893),
]


def clean(text: str) -> str:
    """Scanned/plain-text book -> paragraphs: drop Gutenberg boilerplate, page numbers and running heads, join
    hard-wrapped lines and end-of-line hyphenation."""
    m = re.search(r"\*\*\* ?START OF (THE|THIS) PROJECT GUTENBERG.*?\*\*\*", text)
    if m:
        text = text[m.end():]
    m = re.search(r"\*\*\* ?END OF (THE|THIS) PROJECT GUTENBERG", text)
    if m:
        text = text[:m.start()]
    text = text.replace("\r", "")
    text = re.sub(r"-\n\s*(?=[a-z])", "", text)                      # hyphenated line breaks
    paras = []
    for block in re.split(r"\n\s*\n", text):
        lines = [ln.strip() for ln in block.split("\n")]
        lines = [ln for ln in lines if ln and not re.fullmatch(r"[\divxlcIVXLC .|]{1,6}", ln)]
        p = " ".join(lines)
        if len(p.split()) >= 4:
            paras.append(re.sub(r"\s{2,}", " ", p))
    return "\n".join(paras)


def _download(c, key: str) -> tuple[str, str]:
    kind, ref = key.split(":", 1)
    if kind == "gutenberg":
        url = f"https://www.gutenberg.org/cache/epub/{ref}/pg{ref}.txt"
        src = f"https://www.gutenberg.org/ebooks/{ref}"
    else:
        ident, fname = ref.split("/", 1)
        url = f"https://archive.org/download/{ident}/{fname}"
        src = f"https://archive.org/details/{ident}"
    r = c.get(url, follow_redirects=True)
    r.raise_for_status()
    return src, r.text


def ingest_books(books: list[Book] | None = None, progress=None, sleep=time.sleep) -> dict[str, int]:
    counts: dict[str, int] = {}
    with client() as c:
        for b in books or BOOKS:
            try:
                src, raw = _download(c, b.key)
                text = clean(raw)
                if b.start and (m := re.search(b.start, "\n" + text)):
                    text = ("\n" + text)[m.start():]
                if b.end and (m := re.search(b.end, text)):
                    text = text[:m.start()]
                res = store_document(src, f"{b.title} ({b.author}, {b.year})", text, kind="book", creator=b.author,
                                     min_mentions=0, extra_meta={"year": b.year, "rights": "US public domain (published <= 1930)",
                                                                 "note": f"book text from {b.key}"})
            except Exception as exc:  # noqa: BLE001 - one bad book must not stop the batch
                res = StoreResult("error", info={"error": repr(exc)})
            counts[res.status] = counts.get(res.status, 0) + 1
            if progress:
                progress(b.title, res)
            sleep(3.0)
    return counts


def ingest_local(folder: Path, progress=None) -> dict[str, int]:
    """Books the owner provides (PDF / EPUB / TXT). Stored privately; never redistributed."""
    counts: dict[str, int] = {}
    for p in sorted(folder.iterdir()):
        suf = p.suffix.lower()
        try:
            if suf == ".txt":
                text = clean(p.read_text(errors="ignore"))
            elif suf == ".pdf":
                from pypdf import PdfReader

                text = clean("\n\n".join((pg.extract_text() or "") for pg in PdfReader(str(p)).pages))
            elif suf == ".epub":
                import zipfile

                import trafilatura

                with zipfile.ZipFile(p) as z:
                    htmls = [z.read(n).decode("utf-8", "ignore") for n in sorted(z.namelist()) if n.endswith((".xhtml", ".html", ".htm"))]
                text = "\n".join(trafilatura.extract(h) or "" for h in htmls)
            else:
                continue
            res = store_document(f"file://{p.name}", p.stem, text, kind="book", creator=None, min_mentions=0,
                                 extra_meta={"rights": "owner-provided copy; private research only"})
        except Exception as exc:  # noqa: BLE001
            res = StoreResult("error", info={"error": repr(exc)})
        counts[res.status] = counts.get(res.status, 0) + 1
        if progress:
            progress(p.name, res)
    return counts
