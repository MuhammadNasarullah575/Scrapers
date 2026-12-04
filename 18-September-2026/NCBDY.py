# NCBDY.py - Bandai Namco Holdings Inc. (Ticker: NCBDY / 7832.T) News Scraper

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

# Ensure UTF-8 output on Windows console
if sys.platform == "win32":
    try:
        if sys.stdout and hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

logging.basicConfig(level=logging.INFO, format="%(levelname)s:%(name)s:%(message)s")
logger = logging.getLogger(__name__)


class NCBDYScraper:
    SITE_NAME = "Bandai Namco Holdings Inc."
    TICKER = "NCBDY"

    BASE_URL = "https://www.bandainamco.co.jp"
    NEWS_URLS = [
        "https://www.bandainamco.co.jp/releases/index.html",
        "https://www.bandainamco.co.jp/group/release.php",
    ]
    DEFAULT_IMAGE = ""

    RSS_URLS = [
        "https://news.google.com/rss/search?q=%22Bandai+Namco%22&hl=en-US&gl=US&ceid=US:en",
        "https://feeds.finance.yahoo.com/rss/2.0/headline?s=NCBDY",
    ]

    def __init__(self, hours_limit: int = 720, max_articles: int = 50):
        # 720 hours = 30 days window
        self.hours_limit = hours_limit
        self.max_articles = max_articles
        self.headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/140.0.0.0 Safari/537.36"
            ),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9,ja;q=0.8",
        }
        self.session = requests.Session()
        self.session.headers.update(self.headers)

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

    def clean_summary(self, summary: Optional[str], title: Optional[str] = "") -> str:
        s = self.clean_text(summary)
        t = self.clean_text(title)
        if not s:
            return ""
        if not t:
            return s
        t_clean = re.sub(r"[^a-zA-Z0-9\u3040-\u309F\u30A0-\u30FF\u4E00-\u9FFF]", "", t.lower())
        s_clean = re.sub(r"[^a-zA-Z0-9\u3040-\u309F\u30A0-\u30FF\u4E00-\u9FFF]", "", s.lower())
        if s_clean == t_clean:
            return ""
        if s_clean.startswith(t_clean) and (len(s_clean) - len(t_clean) < 40):
            return ""
        if t_clean.startswith(s_clean) and (len(t_clean) - len(s_clean) < 40):
            return ""
        return s

    def parse_date(self, value: Any) -> Optional[datetime]:
        if not value:
            return None
        try:
            val = self.clean_text(str(value))
            # Normalize Japanese Date format: 2026年03月15日 -> 2026-03-15
            val = re.sub(r"(\d{4})年(\d{1,2})月(\d{1,2})日", r"\1-\2-\3", val)
            val = val.replace(".", "-").replace("/", "-")
            val = re.sub(r"(PR Newswire|Business Wire|Kyodo News).*$", "", val, flags=re.I).strip()
            
            tzinfos = {
                "JST": 32400,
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

    def is_pdf(self, url: Optional[str]) -> bool:
        """Identifies and drops PDF URLs immediately to prevent download latency."""
        if not url:
            return False
        clean_url = str(url).lower().split("?")[0].split("#")[0]
        return clean_url.endswith(".pdf")

    # ========================================================
    # METHOD 1: OFFICIAL WEBSITE HTML SCRAPER
    # ========================================================
    def scrape_html(self) -> List[Dict[str, Any]]:
        """Scrapes headlines directly from Bandai Namco release pages."""
        articles = []
        seen_urls = set()

        for page_url in self.NEWS_URLS:
            try:
                resp = self.session.get(page_url, timeout=12)
                if resp.status_code != 200:
                    logger.warning(f"Failed to fetch {page_url} (HTTP {resp.status_code})")
                    continue

                # Bandai Namco Japanese pages frequently use Shift_JIS or UTF-8
                if resp.encoding.lower() not in ["utf-8", "shift_jis", "euc-jp"]:
                    resp.encoding = resp.apparent_encoding or "utf-8"

                soup = BeautifulSoup(resp.text, "html.parser")

                containers = soup.select(
                    "article, .news-list li, .release-list li, dl, tr, .c-news-list__item, li"
                )

                for item in containers:
                    link = item.find("a", href=True)
                    if not link:
                        continue

                    raw_href = link.get("href", "").strip()
                    if not raw_href:
                        continue

                    full_url = urljoin(page_url, raw_href)

                    # Nullify/Skip PDF links
                    if self.is_pdf(full_url):
                        continue

                    title = self.clean_text(link.get_text(strip=True))
                    if not title or len(title) < 10 or full_url in seen_urls:
                        continue

                    if any(nav in raw_href.lower() for nav in ["#", "javascript:", "contact", "privacy", "terms", "sitemap"]):
                        continue

                    # Extract Date
                    date_el = (
                        item.find("time")
                        or item.find("dt")
                        or item.find(class_=lambda c: c and any(k in str(c).lower() for k in ["date", "time", "day"]))
                    )
                    date_str = date_el.get_text(strip=True) if date_el else ""

                    if date_str and not re.search(r"\d{4}", date_str):
                        date_str = ""

                    dt = self.parse_date(date_str)
                    pub_date_iso = dt.isoformat() if dt else datetime.now(timezone.utc).isoformat()

                    img_el = item.find("img", src=True)
                    img_url = self.clean_image_url(urljoin(self.BASE_URL, img_el.get("src", ""))) if img_el else self.DEFAULT_IMAGE

                    seen_urls.add(full_url)
                    articles.append({
                        "url": full_url,
                        "title": title,
                        "summary": f"{self.SITE_NAME}: {title}",
                        "image_url": img_url,
                        "date": pub_date_iso,
                        "source": self.SITE_NAME,
                        "language": "ja" if re.search(r"[\u3040-\u309F\u30A0-\u30FF\u4E00-\u9FFF]", title) else "en",
                        "scraped_at": datetime.now(timezone.utc).isoformat(),
                        "_dt": dt or datetime.min.replace(tzinfo=timezone.utc),
                    })
            except Exception as e:
                logger.debug(f"HTML extraction failed for {page_url}: {e}")

        logger.info(f"Website HTML extracted {len(articles)} items.")
        return articles

    # ========================================================
    # METHOD 2: RSS FEEDS (Google News & Yahoo Finance)
    # ========================================================
    def scrape_rss(self) -> List[Dict[str, Any]]:
        """Scrapes RSS news feeds for Bandai Namco coverage."""
        if not feedparser:
            logger.warning("feedparser not installed. Skipping RSS scraper.")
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

                    # Filter out PDFs
                    if self.is_pdf(link):
                        continue

                    lower_title = title.lower()
                    if not any(k in lower_title for k in ["bandai", "namco", "ncbdy", "7832"]):
                        continue

                    title_clean = re.sub(r"\s*-\s*[^-]+$", "", title).strip() or title
                    pub_date = (
                        getattr(entry, "published", None)
                        or getattr(entry, "pubDate", None)
                        or getattr(entry, "updated", None)
                    )
                    dt = self.parse_date(pub_date)
                    pub_date_iso = dt.isoformat() if dt else datetime.now(timezone.utc).isoformat()

                    raw_summary = getattr(entry, "summary", "") or getattr(entry, "description", "")
                    clean_summary = self.clean_text(BeautifulSoup(raw_summary, "html.parser").get_text()) if raw_summary else title_clean

                    source_name = self.TICKER
                    if hasattr(entry, "source") and isinstance(entry.source, dict) and entry.source.get("title"):
                        source_name = self.clean_text(entry.source["title"])
                    elif "yahoo" in feed_url:
                        source_name = "Yahoo Finance"
                    elif "google" in feed_url:
                        source_name = "Google News"

                    articles.append({
                        "url": link,
                        "title": title_clean,
                        "summary": clean_summary,
                        "image_url": self.DEFAULT_IMAGE,
                        "date": pub_date_iso,
                        "source": source_name,
                        "language": "en",
                        "scraped_at": datetime.now(timezone.utc).isoformat(),
                        "_dt": dt or datetime.min.replace(tzinfo=timezone.utc),
                    })
            except Exception as e:
                logger.error(f"Error fetching RSS {feed_url}: {e}")

        logger.info(f"RSS feeds extracted {len(articles)} items.")
        return articles

    # ========================================================
    # METHOD 3: PLAYWRIGHT HEADLESS FALLBACK
    # ========================================================
    def scrape_playwright(self) -> List[Dict[str, Any]]:
        """Headless browser fallback for client-side rendered releases."""
        if not sync_playwright:
            logger.warning("Playwright not installed. Skipping browser scraper.")
            return []

        articles = []
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                page = browser.new_page(user_agent=self.headers["User-Agent"])
                
                for target_url in self.NEWS_URLS:
                    try:
                        page.goto(target_url, timeout=15000, wait_until="domcontentloaded")
                        page.wait_for_timeout(1500)

                        soup = BeautifulSoup(page.content(), "html.parser")
                        for link in soup.select("a[href]"):
                            href = link.get("href", "").strip()
                            full_url = urljoin(target_url, href)

                            if self.is_pdf(full_url):
                                continue

                            title = self.clean_text(link.get_text(strip=True))
                            if title and len(title) > 12 and any(k in href.lower() for k in ["release", "news", "topics", "press"]):
                                articles.append({
                                    "url": full_url,
                                    "title": title,
                                    "summary": f"{self.SITE_NAME}: {title}",
                                    "image_url": self.DEFAULT_IMAGE,
                                    "date": datetime.now(timezone.utc).isoformat(),
                                    "source": self.SITE_NAME,
                                    "language": "ja" if re.search(r"[\u3040-\u309F\u30A0-\u30FF\u4E00-\u9FFF]", title) else "en",
                                    "scraped_at": datetime.now(timezone.utc).isoformat(),
                                    "_dt": datetime.now(timezone.utc),
                                })
                    except Exception as loop_e:
                        logger.debug(f"Playwright navigation issue on {target_url}: {loop_e}")

                browser.close()
        except Exception as e:
            logger.debug(f"Playwright fallback failed: {e}")

        return articles

    # ========================================================
    # MAIN ORCHESTRATOR: scrape_headlines
    # ========================================================
    def scrape_headlines(self) -> List[Dict[str, Any]]:
        raw_candidates = []

        # 1. HTML Scraping
        logger.info("Attempting Technique 1: Official Website HTML...")
        try:
            html_articles = self.scrape_html()
            if html_articles:
                raw_candidates.extend(html_articles)
        except Exception as e:
            logger.error(f"Technique 1 (HTML) failed: {e}")

        # 2. RSS Feeds Scraping
        logger.info("Attempting Technique 2: RSS Feeds...")
        try:
            rss_articles = self.scrape_rss()
            if rss_articles:
                raw_candidates.extend(rss_articles)
        except Exception as e:
            logger.error(f"Technique 2 (RSS) failed: {e}")

        # 3. Playwright Fallback
        if not raw_candidates:
            logger.info("Techniques 1 & 2 yielded 0 articles. Falling back to Technique 3: Playwright...")
            try:
                browser_articles = self.scrape_playwright()
                if browser_articles:
                    raw_candidates.extend(browser_articles)
            except Exception as e:
                logger.error(f"Technique 3 (Playwright) failed: {e}")

        # Deduplicate by URL and normalized Title
        seen_urls = set()
        seen_titles = set()
        unique_articles = []

        for art in raw_candidates:
            url_key = art.get("url", "").strip().lower()
            title_key = re.sub(r"[^a-zA-Z0-9\u3040-\u309F\u30A0-\u30FF\u4E00-\u9FFF]", "", art.get("title", "").lower())

            if not url_key or url_key in seen_urls:
                continue
            if not title_key or title_key in seen_titles:
                continue

            seen_urls.add(url_key)
            seen_titles.add(title_key)
            unique_articles.append(art)

        # Sort newest first
        unique_articles.sort(
            key=lambda x: x.get("_dt", datetime.min.replace(tzinfo=timezone.utc)),
            reverse=True,
        )

        # 30-day window priority with graceful fallback
        filtered = [a for a in unique_articles if self.is_recent(a.get("_dt"))]
        target_count = min(10, self.max_articles)
        if len(filtered) < target_count:
            seen_u = {a["url"] for a in filtered}
            for a in unique_articles:
                if a["url"] not in seen_u:
                    filtered.append(a)
                    seen_u.add(a["url"])
                    if len(filtered) >= target_count:
                        break
        final_list = filtered

        # Standard 8-field schema output
        output = []
        for a in final_list[: self.max_articles]:
            cleaned_record = {
                "url": a["url"],
                "title": a["title"],
                "summary": a.get("summary") or a["title"],
                "image_url": self.clean_image_url(a.get("image_url")),
                "date": a.get("date") or datetime.now(timezone.utc).isoformat(),
                "source": a.get("source") or self.TICKER,
                "language": a.get("language") or "en",
                "scraped_at": a.get("scraped_at") or datetime.now(timezone.utc).isoformat(),
            }
            output.append(cleaned_record)

        logger.info(f"Total verified headlines scraped for {self.TICKER}: {len(output)}")
        return output


if __name__ == "__main__":
    scraper = NCBDYScraper(hours_limit=720, max_articles=10)
    results = scraper.scrape_headlines()

    print(f"\n==================== TOTAL ARTICLES SCRAPED: {len(results)} ====================")
    for i, article in enumerate(results, 1):
        print(f"\n[{i}]")
        print("URL        :", article.get("url", ""))
        print("TITLE      :", article.get("title", ""))
        print("SUMMARY    :", article.get("summary", ""))
        print("IMAGE_URL  :", article.get("image_url", ""))
        print("DATE       :", article.get("date", ""))
        print("SOURCE     :", article.get("source", ""))
        print("LANGUAGE   :", article.get("language", ""))
        print("SCRAPED_AT :", article.get("scraped_at", ""))