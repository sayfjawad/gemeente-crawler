import asyncio, json, os, re, hashlib
from urllib.parse import urljoin, urlparse
from datetime import datetime
import httpx
from bs4 import BeautifulSoup
import urllib.robotparser as robotparser
import trafilatura
from pdfminer.high_level import extract_text as pdf_text
from rapidfuzz import fuzz
from dateutil import parser as dateparser
from playwright.async_api import async_playwright

START_URL = os.environ.get("START_URL", "https://www.voorbeeld-gemeente.nl/")
ALLOWED_HOST = urlparse(START_URL).netloc
OUT_DIR = "out"
os.makedirs(OUT_DIR, exist_ok=True)
DOCS_PATH = os.path.join(OUT_DIR, "docs.jsonl")

KEYWORDS = [
    "raadsinformatie", "raadsvergadering", "besluit", "verordening", "beleids", "nota",
    "bekendmaking", "omgevingsvergunning", "subsidie", "parkeren", "tarief", "afval", "APV",
    "commissie", "agenda", "verslag", "stukken", "college", "b&w", "woon", "sociaal", "jeugd"
]
PDF_PAT = re.compile(r"\.pdf($|[\?#])", re.I)


def fits_scope(u: str) -> bool:
    p = urlparse(u)
    return p.netloc == ALLOWED_HOST and p.scheme in ("http", "https")


async def fetch_robots():
    rob = f"https://{ALLOWED_HOST}/robots.txt"
    rp = robotparser.RobotFileParser()
    try:
        rp.set_url(rob)
        rp.read()
    except Exception:
        pass
    return rp


def sha(s: bytes) -> str:
    return hashlib.sha256(s).hexdigest()


def crude_date(text: str):
    for pat in [r"\b(\d{1,2}\s+[A-Za-z]+\s+\d{4})\b", r"\b(\d{4}-\d{2}-\d{2})\b"]:
        m = re.search(pat, text)
        if m:
            try:
                return dateparser.parse(m.group(1)).date().isoformat()
            except:
                pass
    return None


def keyword_score(url: str, title: str, text: str):
    hay = " ".join([url.lower(), title.lower() if title else "", text[:1000].lower() if text else ""])
    score = max((fuzz.partial_ratio(k, hay) for k in KEYWORDS), default=0) / 100.0
    return score


def html_extract(url: str, html: str):
    downloaded = trafilatura.bare_extraction(html, url=url, include_comments=False, include_tables=True)
    if downloaded and downloaded.get("text"):
        title = downloaded.get("title") or (
            BeautifulSoup(html, "lxml").title.string if BeautifulSoup(html, "lxml").title else "")
        text = downloaded["text"]
        pub = downloaded.get("date") or crude_date(text)
        return title or "", text, pub
    soup = BeautifulSoup(html, "lxml")
    title = soup.title.string if soup.title else ""
    main = soup.get_text(" ", strip=True)
    return title or "", main, crude_date(main)


def pdf_extract_bytes(data: bytes):
    # Save temp
    tmp = os.path.join(OUT_DIR, "_tmp.pdf")
    with open(tmp, "wb") as f:
        f.write(data)
    try:
        txt = pdf_text(tmp) or ""
    except Exception:
        txt = ""
    try:
        os.remove(tmp)
    except Exception:
        pass
    return txt


async def crawl():
    robots = await fetch_robots()
    queue = [START_URL]
    seen = set()
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True)
        ctx = await browser.new_context(user_agent="Mozilla/5.0 (compatible; GemeenteCrawler/1.0)")
        async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
            while queue:
                url = queue.pop(0)
                if url in seen or not fits_scope(url): continue
                if not robots.can_fetch("*", url):
                    continue
                seen.add(url)

                if PDF_PAT.search(url):
                    try:
                        r = await client.get(url)
                        if r.status_code == 200 and "pdf" in r.headers.get("content-type", "").lower():
                            data = r.content
                            h = sha(data);
                            pth = os.path.join(OUT_DIR, f"{h}.pdf")
                            open(pth, "wb").write(data)
                            text = pdf_extract_bytes(data)
                            title = os.path.basename(urlparse(url).path)
                            pub = crude_date(text) or r.headers.get("last-modified")
                            await save_doc(url, title, text, "pdf", pub, pth)
                    except Exception:
                        pass
                    continue

                try:
                    page = await ctx.new_page()
                    await page.goto(url, wait_until="domcontentloaded")
                    html = await page.content()
                    await page.close()
                except Exception:
                    continue

                title, text, pub = html_extract(url, html)
                if len(text) < 500:  # skip thin pages
                    continue

                rel = keyword_score(url, title, text)
                if rel < 0.55:
                    continue

                await save_doc(url, title, text, "html", pub, None)

                soup = BeautifulSoup(html, "lxml")
                for a in soup.find_all("a", href=True):
                    nxt = urljoin(url, a["href"])
                    if fits_scope(nxt) and nxt not in seen:
                        low = nxt.lower()
                        if any(x in low for x in
                               [".jpg", ".png", ".svg", ".gif", ".zip", "/login", "/search", "mailto:", "tel:"]):
                            continue
                        queue.append(nxt)
    await ctx.close()
    await browser.close()


async def save_doc(url, title, text, kind, published_at, source_path):
    record = {
        "id": hashlib.sha1(url.encode()).hexdigest(),
        "url": url,
        "title": title.strip() if title else "",
        "text": text.strip(),
        "doc_type": kind,
        "published_at": published_at if isinstance(published_at, str) else None,
        "fetched_at": datetime.utcnow().isoformat() + "Z",
        "source_path": source_path,
        "site": ALLOWED_HOST,
        "sha256": hashlib.sha256(text.encode()).hexdigest()
    }
    with open(DOCS_PATH, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")
    print("saved:", url)


if __name__ == "__main__":
    asyncio.run(crawl())
