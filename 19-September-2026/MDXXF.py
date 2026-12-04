# MDXXF.py - PharmAla Biotech Holdings Inc. (Ticker: MDXXF / CSE: MDXX) News Scraper

import re
import sys
import logging
from datetime import datetime, timezone, timedelta
from typing import List, Dict, Any, Optional
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup
from dateutil import parser as date_parser

try:
    import feedparser
except ImportError:
    feedparser = None

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None

try:
    from playwright_stealth import stealth_sync
except ImportError:
    stealth_sync = None

# Windows console par UTF-8 encoding ensure karne ke liye
if sys.platform == "win32":
    try:
        if sys.stdout and hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

logging.basicConfig(level=logging.INFO, format="%(levelname)s:%(name)s:%(message)s")
logger = logging.getLogger(__name__)


class MDXXFScraper:
    SITE_NAME = "PharmAla Biotech Holdings Inc."
    TICKER = "MDXXF"
    BASE_URL = "https://pharmala.ca"
    DEFAULT_NEWS_URL = "https://pharmala.ca/media"
    DEFAULT_IMAGE = ""

    # RSS fallback feeds (Sirf tab chalenge jab web pages par kuch na mile)
    RSS_URLS = [
        "https://news.google.com/rss/search?q=%22PharmAla+Biotech%22+OR+%22MDXXF%22&hl=en-US&gl=US&ceid=US:en",
        "https://feeds.finance.yahoo.com/rss/2.0/headline?s=MDXXF",
    ]

    def __init__(self, hours_limit: int = 720, max_articles: int = 50):
        self.hours_limit = hours_limit
        self.max_articles = max_articles
        self.headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            ),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
        }
        self.session = requests.Session()
        self.session.headers.update(self.headers)

    def clean_text(self, text: Optional[str]) -> str:
        if not text:
            return ""
        text = str(text)
        if "<" in text and ">" in text:
            try:
                text = BeautifulSoup(text, "html.parser").get_text(separator=" ", strip=True)
            except Exception:
                text = re.sub(r"<[^>]+>", " ", text)
        text = text.replace("\xa0", " ").replace("&nbsp;", " ")
        return re.sub(r"\s+", " ", text).strip()

    def parse_date(self, value: Any) -> Optional[datetime]:
        if not value:
            return None
        try:
            val = self.clean_text(str(value))
            tzinfos = {"ET": -18000, "EDT": -14400, "EST": -18000, "CST": -21600, "CDT": -18000}
            dt = date_parser.parse(val, tzinfos=tzinfos, fuzzy=True)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc)
        except Exception:
            return None

    def is_recent(self, dt: Optional[datetime]) -> bool:
        if not dt:
            return True
        cutoff = datetime.now(timezone.utc) - timedelta(hours=self.hours_limit)
        return dt >= cutoff

    # ========================================================
    # METHOD 1: PAGE SCRAPING VIA REQUESTS (First Priority)
    # ========================================================
    def scrape_from_urls(self, urls: List[str]) -> List[Dict[str, Any]]:
        articles = []
        for url in urls:
            url_clean = url.strip()
            if not url_clean:
                continue

            # PDF link bypass (Network call load nahi hoga, summary null hogi)
            if url_clean.lower().endswith(".pdf"):
                logger.info(f"PDF direct link mila: {url_clean}. Parsing null kar di gayi hai.")
                raw_title = url_clean.split("/")[-1].replace(".pdf", "").replace("_", " ").replace("-", " ")
                articles.append({
                    "url": url_clean,
                    "title": f"{self.SITE_NAME} - {raw_title.strip()}",
                    "summary": None,
                    "image_url": "",
                    "date": datetime.now(timezone.utc).isoformat(),
                    "source": self.TICKER,
                    "language": "en",
                    "scraped_at": datetime.now(timezone.utc).isoformat(),
                    "_dt": datetime.now(timezone.utc),
                })
                continue

            try:
                resp = self.session.get(url_clean, timeout=12)
                if resp.status_code == 200:
                    soup = BeautifulSoup(resp.text, "html.parser")
                    extracted = self._parse_html(soup, url_clean)
                    articles.extend(extracted)
            except Exception as e:
                logger.warning(f"Requests error on {url_clean}: {e}")

        return articles

    def _parse_html(self, soup: BeautifulSoup, base_url: str) -> List[Dict[str, Any]]:
        extracted = []
        seen_titles = set()

        containers = soup.select(
            "article, .media-item, .news-item, .post, .blog-post, .card, div[class*='post'], li[class*='item']"
        )
        if not containers:
            containers = soup.select("div.collection-item, div.w-dyn-item, a[href*='/media/'], a[href*='/news/']")

        for node in containers:
            link = node if node.name == "a" and node.has_attr("href") else node.find("a", href=True)
            if not link:
                continue

            href = link.get("href", "").strip()
            title_tag = node.find(["h1", "h2", "h3", "h4", ".title"]) or link
            title = self.clean_text(title_tag.get_text(strip=True))

            if not title or len(title) < 12 or title in seen_titles:
                continue

            if href.startswith("#") or any(skip in href.lower() for skip in ["contact", "privacy", "terms", "about"]):
                continue

            full_url = urljoin(base_url, href)

            # Date identification
            date_el = node.find("time") or node.find(class_=lambda val: val and "date" in str(val).lower())
            date_str = date_el.get_text(strip=True) if date_el else ""
            dt = self.parse_date(date_str)

            # PDF bypass check
            is_pdf = full_url.lower().endswith(".pdf")
            summary = None if is_pdf else f"{self.SITE_NAME}: {title}"

            seen_titles.add(title)
            extracted.append({
                "url": full_url,
                "title": title,
                "summary": summary,
                "image_url": self.DEFAULT_IMAGE,
                "date": dt.isoformat() if dt else datetime.now(timezone.utc).isoformat(),
                "source": self.TICKER,
                "language": "en",
                "scraped_at": datetime.now(timezone.utc).isoformat(),
                "_dt": dt or datetime.min.replace(tzinfo=timezone.utc),
            })

        return extracted

    # ========================================================
    # METHOD 2: PLAYWRIGHT + STEALTH (Priority 2 Fallback)
    # ========================================================
    def scrape_playwright_stealth(self, urls: List[str]) -> List[Dict[str, Any]]:
        if not sync_playwright:
            logger.warning("Playwright installed nahi hai. Playwright step skip ho raha hai.")
            return []

        articles = []
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                context = browser.new_context(
                    user_agent=self.headers["User-Agent"],
                    viewport={"width": 1280, "height": 800}
                )
                page = context.new_page()

                # Stealth activate karein
                if stealth_sync:
                    stealth_sync(page)

                for url in urls:
                    if url.lower().endswith(".pdf"):
                        continue
                    try:
                        page.goto(url, timeout=20000, wait_until="domcontentloaded")
                        page.wait_for_timeout(2000)
                        content = page.content()
                        soup = BeautifulSoup(content, "html.parser")
                        items = self._parse_html(soup, url)
                        articles.extend(items)
                    except Exception as err:
                        logger.warning(f"Playwright navigation issue on {url}: {err}")

                browser.close()
        except Exception as e:
            logger.error(f"Playwright execution error: {e}")

        return articles

    # ========================================================
    # METHOD 3: RSS FALLBACK (Lowest Priority)
    # ========================================================
    def scrape_rss_fallback(self) -> List[Dict[str, Any]]:
        if not feedparser:
            return []

        articles = []
        for feed_url in self.RSS_URLS:
            try:
                feed = feedparser.parse(feed_url)
                for entry in feed.entries:
                    title = self.clean_text(getattr(entry, "title", ""))
                    link = getattr(entry, "link", "").strip()
                    if not title or not link:
                        continue

                    lower_title = title.lower()
                    if not any(k in lower_title for k in ["pharmala", "mdxxf", "mdxx"]):
                        continue

                    title_clean = re.sub(r"\s*-\s*[^-]+$", "", title).strip() or title
                    pub_date = getattr(entry, "published", None) or getattr(entry, "pubDate", None)
                    dt = self.parse_date(pub_date)

                    articles.append({
                        "url": link,
                        "title": title_clean,
                        "summary": title_clean,
                        "image_url": self.DEFAULT_IMAGE,
                        "date": dt.isoformat() if dt else datetime.now(timezone.utc).isoformat(),
                        "source": self.TICKER,
                        "language": "en",
                        "scraped_at": datetime.now(timezone.utc).isoformat(),
                        "_dt": dt or datetime.min.replace(tzinfo=timezone.utc),
                    })
            except Exception as e:
                logger.error(f"RSS fallback error on {feed_url}: {e}")

        return articles

    # ========================================================
    # MAIN PIPELINE: scrape_headlines
    # ========================================================
    def scrape_headlines(self, input_urls: Optional[List[str]] = None) -> List[Dict[str, Any]]:
        target_urls = input_urls if input_urls else [self.DEFAULT_NEWS_URL]
        raw_candidates = []

        # 1. First Priority: Direct HTML Page Parsing
        logger.info("Priority 1: Direct HTML page scraping start ho rahi hai...")
        try:
            page_articles = self.scrape_from_urls(target_urls)
            if page_articles:
                raw_candidates.extend(page_articles)
                logger.info(f"HTML scraping kamyab: {len(page_articles)} items milay.")
        except Exception as e:
            logger.error(f"HTML Page scraping error: {e}")

        # 2. Agar page empty ho to Playwright + Stealth ka sahara lein
        if not raw_candidates:
            logger.info("Direct requests par kuch nahi mila. Playwright + Stealth fallback start...")
            try:
                pw_articles = self.scrape_playwright_stealth(target_urls)
                if pw_articles:
                    raw_candidates.extend(pw_articles)
                    logger.info(f"Playwright scraping kamyab: {len(pw_articles)} items milay.")
            except Exception as e:
                logger.error(f"Playwright fallback error: {e}")

        # 3. Lowest Priority: RSS Feed (Sirf jab dono tareeqay fail hon)
        if not raw_candidates:
            logger.warning("Pages aur Playwright se data nahi mila. RSS fallback chala rahe hain...")
            raw_candidates.extend(self.scrape_rss_fallback())

        # Deduplication
        seen_urls = set()
        seen_titles = set()
        unique_articles = []

        for art in raw_candidates:
            url_key = art.get("url", "").strip().lower()
            title_key = re.sub(r"[^a-zA-Z0-9]", "", art.get("title", "").lower())

            if not url_key or url_key in seen_urls:
                continue
            if not title_key or title_key in seen_titles:
                continue

            seen_urls.add(url_key)
            seen_titles.add(title_key)
            unique_articles.append(art)

        # Newest first sorting
        unique_articles.sort(
            key=lambda x: x.get("_dt", datetime.min.replace(tzinfo=timezone.utc)),
            reverse=True
        )

        # Minimum 10 results ko display list me pack karein
        target_count = max(10, min(self.max_articles, len(unique_articles)))
        output = []
        for a in unique_articles[:target_count]:
            output.append({
                "url": a["url"],
                "title": a["title"],
                "summary": a.get("summary"),
                "image_url": a.get("image_url") or "",
                "date": a.get("date") or datetime.now(timezone.utc).isoformat(),
                "source": self.TICKER,
                "language": a.get("language") or "en",
                "scraped_at": a.get("scraped_at") or datetime.now(timezone.utc).isoformat(),
            })

        return output


if __name__ == "__main__":
    # Link yahan pass karein (agar multiple links hon to list me add karein)
    input_links = [
        "https://pharmala.ca/media"
    ]

    scraper = MDXXFScraper(hours_limit=720, max_articles=15)
    results = scraper.scrape_headlines(input_urls=input_links)

    # Clean terminal output (No CSV required)
    print("\n" + "=" * 70)
    print(f"TERMINAL SCRAPING RESULTS - TOTAL: {len(results)}")
    print("=" * 70)

    # Kam az kam 10 items display karein
    display_limit = max(10, len(results)) if len(results) >= 10 else len(results)
    for i, item in enumerate(results[:display_limit], 1):
        print(f"\n[{i}]")
        print(f"URL        : {item['url']}")
        print(f"TITLE      : {item['title']}")
        print(f"SUMMARY    : {item['summary']}")
        print(f"IMAGE_URL  : {item['image_url']}")
        print(f"DATE       : {item['date']}")
        print(f"SOURCE     : {item['source']}")
        print(f"LANGUAGE   : {item['language']}")
        print(f"SCRAPED_AT : {item['scraped_at']}")