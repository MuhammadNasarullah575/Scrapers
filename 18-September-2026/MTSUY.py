# MTSUY.py - Mitsubishi Corporation (Ticker: MTSUY) Press Releases & Info Scraper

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

# Windows console par UTF-8 output ensure karne ke liye[cite: 19]
if sys.platform == "win32":
    try:
        if sys.stdout and hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

logging.basicConfig(level=logging.INFO, format="%(levelname)s:%(name)s:%(message)s")
logger = logging.getLogger(__name__)


class MTSUYScraper:
    SITE_NAME = "Mitsubishi Corporation"
    TICKER = "MTSUY"
    BASE_URL = "https://www.mitsubishicorp.com"

    # Multi-link support: Dono official pages ko direct scraping priority di gayi hai
    TARGET_PAGES = [
        ("https://www.mitsubishicorp.com/jp/en/news/release/", "Press Release"),
        ("https://www.mitsubishicorp.com/jp/en/info/", "Notice & Info"),
    ]
    DEFAULT_IMAGE = ""

    # RSS fallback sirf emergency backup ke liye
    RSS_URLS = [
        "https://news.google.com/rss/search?q=%22Mitsubishi+Corporation%22+OR+MTSUY&hl=en-US&gl=US&ceid=US:en",
        "https://feeds.finance.yahoo.com/rss/2.0/headline?s=MTSUY",
    ]

    def __init__(self, hours_limit: int = 720, max_articles: int = 15):
        self.hours_limit = hours_limit
        self.max_articles = max_articles
        self.headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            ),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9,ja;q=0.8",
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

    def clean_image_url(self, url: Optional[str]) -> str:
        if not url or not isinstance(url, str):
            return ""
        u = url.strip()
        if not u.startswith("http"):
            return ""
        u_lower = u.lower().split("?")[0].split("#")[0]
        if u_lower.endswith(".ico") or "favicon" in u_lower:
            return ""
        return u

    def parse_date(self, value: Any) -> Optional[datetime]:
        if not value:
            return None
        try:
            val = self.clean_text(str(value))
            # Japanese date format handling (agar page par aa jaye)
            val = re.sub(r"(\d{4})年(\d{1,2})月(\d{1,2})日", r"\1-\2-\3", val)
            tzinfos = {
                "JST": 32400,  # Japan Standard Time (UTC+9)
                "ET": -18000,
                "EDT": -14400,
                "EST": -18000,
                "UTC": 0,
            }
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
    # METHOD 1: DIRECT MULTI-PAGE SCRAPING (1ST PRIORITY)
    # ========================================================
    def scrape_html(self) -> List[Dict[str, Any]]:
        """Dono provided links se direct web page HTML scrape karta hai."""
        articles = []
        seen_titles = set()

        for page_url, category in self.TARGET_PAGES:
            try:
                resp = self.session.get(page_url, timeout=12)
                if resp.status_code != 200:
                    continue

                soup = BeautifulSoup(resp.text, "html.parser")

                # Mitsubishi news list, dl sets aur general item selectors
                containers = soup.select(
                    "ul.c-listNews li, "
                    "ul.news-list li, "
                    "dl.c-listNews__item, "
                    "div.c-listNews__item, "
                    "div.newsList li, "
                    "ul[class*='news'] li, "
                    "div[class*='release'] li, "
                    "table.table-list tr"
                )

                if not containers:
                    containers = soup.find_all(
                        ["li", "dl", "div", "tr"],
                        class_=lambda c: c and any(k in c.lower() for k in ["news", "release", "item", "info", "list"])
                    )

                for el in containers:
                    link_el = el.select_one("a[href]")
                    if not link_el:
                        continue

                    title_el = el.select_one(".c-listNews__title, .title, p, h2, h3, h4")
                    title = self.clean_text(title_el.get_text()) if title_el else self.clean_text(link_el.get_text())

                    if not title or len(title) < 8:
                        continue

                    # General navigation ya non-news links ko filter karna
                    if any(skip in title.lower() for skip in ["back to top", "privacy policy", "terms of use", "cookie policy"]):
                        continue

                    href = link_el.get("href", "").strip()
                    if not href or href.startswith("#") or "javascript:" in href.lower():
                        continue

                    title_key = re.sub(r"[^\w]", "", title.lower())
                    if title_key in seen_titles:
                        continue

                    # Shart 3: Direct PDF load hone par url ko None (null) set karein
                    is_pdf = href.lower().split("?")[0].endswith(".pdf")
                    final_url = None if is_pdf else urljoin(self.BASE_URL, href)

                    # Date extraction
                    date_el = el.select_one(".c-listNews__date, time, .date, span[class*='date'], dt")
                    date_str = ""
                    if date_el:
                        date_str = date_el.get("datetime") or date_el.get_text(strip=True)
                    dt = self.parse_date(date_str)
                    pub_date_iso = dt.isoformat() if dt else datetime.now(timezone.utc).isoformat()

                    # Summary extraction
                    summary_el = el.select_one(".c-listNews__summary, .summary, p, .desc")
                    summary = self.clean_text(summary_el.get_text()) if summary_el else f"{category}: {title}"

                    # Image extraction
                    img_el = el.select_one("img")
                    img_url = urljoin(self.BASE_URL, img_el.get("src", "")) if img_el and img_el.get("src") else self.DEFAULT_IMAGE

                    seen_titles.add(title_key)
                    articles.append({
                        "url": final_url,
                        "title": title,
                        "summary": summary,
                        "image_url": self.clean_image_url(img_url),
                        "date": pub_date_iso,
                        "source": self.TICKER,
                        "language": "en",
                        "scraped_at": datetime.now(timezone.utc).isoformat(),
                        "_dt": dt or datetime.min.replace(tzinfo=timezone.utc),
                    })

            except Exception as e:
                logger.debug(f"Direct HTML scraping error on {page_url}: {e}")

        logger.info(f"Direct HTML multi-page scraping extracted {len(articles)} items.")
        return articles

    # ========================================================
    # METHOD 2: RSS FALLBACK (Sirf emergency backup ke liye)
    # ========================================================
    def scrape_rss(self) -> List[Dict[str, Any]]:
        """Fallback tabhi activate hoga jab direct pages se 0 items aayein."""
        if not feedparser:
            return []

        articles = []
        for feed_url in self.RSS_URLS:
            try:
                feed = feedparser.parse(feed_url)
                for entry in feed.entries:
                    title = self.clean_text(getattr(entry, "title", ""))
                    link = getattr(entry, "link", "").strip()

                    if not title or not link or not any(k in title.lower() for k in ["mitsubishi", "mtsuy"]):
                        continue

                    # Direct PDF load null check
                    if link.lower().split("?")[0].endswith(".pdf"):
                        link = None

                    title_clean = re.sub(r"\s*-\s*[^-]+$", "", title).strip() or title
                    pub_date = (
                        getattr(entry, "published", None)
                        or getattr(entry, "pubDate", None)
                        or getattr(entry, "updated", None)
                    )
                    dt = self.parse_date(pub_date)
                    pub_date_iso = dt.isoformat() if dt else datetime.now(timezone.utc).isoformat()

                    raw_desc = getattr(entry, "summary", "") or getattr(entry, "description", "")
                    clean_sum = self.clean_text(BeautifulSoup(raw_desc, "html.parser").get_text()) if raw_desc else title_clean

                    articles.append({
                        "url": link,
                        "title": title_clean,
                        "summary": clean_sum,
                        "image_url": self.DEFAULT_IMAGE,
                        "date": pub_date_iso,
                        "source": self.TICKER,
                        "language": "en",
                        "scraped_at": datetime.now(timezone.utc).isoformat(),
                        "_dt": dt or datetime.min.replace(tzinfo=timezone.utc),
                    })
            except Exception as e:
                logger.debug(f"RSS error on {feed_url}: {e}")

        return articles

    # ========================================================
    # MAIN PIPELINE: scrape_headlines
    # ========================================================
    def scrape_headlines(self) -> List[Dict[str, Any]]:
        """1st Priority HTML multi-page scraping pipeline with schema standardization."""
        candidates = []

        # 1st Priority: Web Pages direct scrape
        logger.info("Technique 1: Attempting Direct Scraping on All Provided Links...")
        candidates = self.scrape_html()

        # Fallback tabhi chalega agar direct pages se 0 records hon
        if not candidates:
            logger.info("Page scraping yielded 0 items. Fallback to RSS...")
            candidates = self.scrape_rss()

        # Deduplication
        seen_keys = set()
        deduped = []
        for art in candidates:
            key = re.sub(r"[^\w]", "", art.get("title", "").lower())
            if not key or key in seen_keys:
                continue
            seen_keys.add(key)
            deduped.append(art)

        # Sort newest first
        deduped.sort(key=lambda x: x.get("_dt", datetime.min.replace(tzinfo=timezone.utc)), reverse=True)

        # Recency filter aur fallback
        filtered = [a for a in deduped if self.is_recent(a.get("_dt"))]
        if len(filtered) < self.max_articles:
            already_added = {a["title"] for a in filtered}
            for a in deduped:
                if a["title"] not in already_added:
                    filtered.append(a)
                    if len(filtered) >= self.max_articles:
                        break

        # Standard 8-field schema mapping[cite: 19]
        output = []
        for item in filtered[: self.max_articles]:
            output.append({
                "url": item["url"],  # PDF detect hone par None (null) rahega
                "title": item["title"],
                "summary": item.get("summary") or item["title"],
                "image_url": self.clean_image_url(item.get("image_url")),
                "date": item.get("date") or datetime.now(timezone.utc).isoformat(),
                "source": self.TICKER,
                "language": item.get("language", "en"),
                "scraped_at": item.get("scraped_at") or datetime.now(timezone.utc).isoformat(),
            })

        logger.info(f"Total headlines scraped for {self.TICKER}: {len(output)}")
        return output


if __name__ == "__main__":
    # Terminal console output bina CSV file banaye[cite: 19]
    scraper = MTSUYScraper(hours_limit=720, max_articles=10)
    results = scraper.scrape_headlines()

    print("\n" + "=" * 65)
    print(f"MITSUBISHI CORPORATION (MTSUY) TERMINAL OUTPUT - COUNT: {len(results)}")
    print("=" * 65)

    for idx, row in enumerate(results, 1):
        print(f"\n[{idx}]")
        print("URL        :", row.get("url"))
        print("TITLE      :", row.get("title"))
        print("SUMMARY    :", row.get("summary"))
        print("IMAGE_URL  :", row.get("image_url"))
        print("DATE       :", row.get("date"))
        print("SOURCE     :", row.get("source"))
        print("LANGUAGE   :", row.get("language"))
        print("SCRAPED_AT :", row.get("scraped_at"))