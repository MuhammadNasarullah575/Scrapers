# MICC.py - The Magnum Ice Cream Company (Ticker/Source: MICC) News Scraper

import re
import sys
import logging
from datetime import datetime, timezone, timedelta
from typing import List, Dict, Any, Optional
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup
from dateutil import parser as date_parser

# Windows console UTF-8 support
if sys.platform == "win32":
    try:
        if sys.stdout and hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
logger = logging.getLogger(__name__)


class MICCScraper:
    SITE_NAME = "The Magnum Ice Cream Company"
    TICKER = "MICC"
    BASE_URL = "https://news.magnumicecream.com"

    # Multi-links to scrape
    TARGET_URLS = [
        "https://news.magnumicecream.com/?h=1&t=news",
        "https://news.magnumicecream.com/?h=1&t=power-brands",
        "https://news.magnumicecream.com/?h=1&t=press-release",
    ]

    DEFAULT_IMAGE = ""

    def __init__(self, hours_limit: int = 720, max_articles: int = 30):
        # 720 hours = 30 days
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

    def filter_pdf(self, url: Optional[str]) -> Optional[str]:
        """PDF URL hone par null return karta hai taaki time bache."""
        if not url:
            return None
        clean_u = url.split("?")[0].split("#")[0].lower()
        if clean_u.endswith(".pdf"):
            return None
        return url

    def parse_date(self, value: Any) -> Optional[datetime]:
        if not value:
            return None
        try:
            val = self.clean_text(str(value))
            # Clean unwanted timezone text patterns common on news portals
            val = re.sub(r"Europe/Amsterdam", "CEST", val, flags=re.I)
            val = val.replace("|", " ").strip()
            
            tzinfos = {
                "CEST": 7200,
                "CET": 3600,
                "ET": -18000,
                "EDT": -14400,
                "EST": -18000,
            }
            dt = date_parser.parse(val, tzinfos=tzinfos, fuzzy=True, dayfirst=True)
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
    # METHOD: DIRECT PAGE HTML SCRAPER (PRIORITY 1)
    # ========================================================
    def scrape_html_pages(self) -> List[Dict[str, Any]]:
        """Directly parses target newsroom pages without using RSS feed."""
        articles = []

        for target_url in self.TARGET_URLS:
            logger.info(f"Scraping page: {target_url}")
            try:
                resp = self.session.get(target_url, timeout=12)
                if resp.status_code != 200:
                    logger.warning(f"HTTP {resp.status_code} on {target_url}")
                    continue

                soup = BeautifulSoup(resp.text, "html.parser")

                # Common list containers and article selectors
                items = soup.select(
                    "article, .news-item, .views-row, .media-item, "
                    "li:has(a[href*='/news/']), li:has(a[href*='detail'])"
                )

                # Fallback to scanning anchor tags if wrapper tags are generic
                if not items:
                    items = soup.find_all("li")

                for item in items:
                    link_tag = item.find("a", href=True)
                    if not link_tag:
                        continue

                    raw_href = link_tag.get("href", "").strip()
                    if not raw_href or raw_href.startswith("#") or "javascript:" in raw_href.lower():
                        continue

                    # Filter out navigation / footer links
                    if any(nav in raw_href.lower() for nav in ["contact", "privacy", "terms", "cookie", "rss"]):
                        continue

                    full_url = urljoin(self.BASE_URL, raw_href)

                    # PDF Check
                    final_url = self.filter_pdf(full_url)
                    if not final_url:
                        continue

                    # Title Extraction
                    title_elem = item.find(["h2", "h3", "h4"]) or link_tag
                    title = self.clean_text(title_elem.get_text())

                    if not title or len(title) < 10:
                        continue

                    # Date Extraction
                    date_elem = item.find("time") or item.find(class_=lambda c: c and any(k in str(c).lower() for k in ["date", "time", "published"]))
                    date_str = ""
                    if date_elem:
                        date_str = date_elem.get_text(strip=True)
                    else:
                        # Search for date pattern (e.g., DD. MM. YYYY or Month DD, YYYY)
                        raw_text = item.get_text(separator=" ", strip=True)
                        date_match = re.search(r"(\d{1,2}[\.\/\-]\s*\d{1,2}[\.\/\-]\s*\d{4})", raw_text)
                        if date_match:
                            date_str = date_match.group(1)

                    dt = self.parse_date(date_str)
                    pub_date_iso = dt.isoformat() if dt else datetime.now(timezone.utc).isoformat()

                    # Image Extraction
                    img_tag = item.find("img", src=True)
                    image_url = urljoin(self.BASE_URL, img_tag["src"]) if img_tag else self.DEFAULT_IMAGE

                    articles.append({
                        "url": final_url,
                        "title": title,
                        "summary": f"{self.SITE_NAME}: {title}",
                        "image_url": self.clean_image_url(image_url),
                        "date": pub_date_iso,
                        "source": self.TICKER,
                        "language": "en",
                        "scraped_at": datetime.now(timezone.utc).isoformat(),
                        "_dt": dt or datetime.min.replace(tzinfo=timezone.utc),
                    })

            except Exception as e:
                logger.error(f"Error scraping {target_url}: {e}")

        logger.info(f"Extracted {len(articles)} candidate items from all pages.")
        return articles

    # ========================================================
    # MAIN SCRAPING PIPELINE
    # ========================================================
    def scrape_headlines(self) -> List[Dict[str, Any]]:
        """Scrapes headlines, deduplicates, prioritizes dates, and limits output."""
        raw_candidates = self.scrape_html_pages()

        # Deduplicate by URL and normalized Title
        seen_urls = set()
        seen_titles = set()
        unique_articles = []

        for art in raw_candidates:
            url_key = (art.get("url") or "").strip().lower()
            title_key = re.sub(r"[^a-zA-Z0-9]", "", art.get("title", "").lower())

            if not url_key or url_key in seen_urls:
                continue
            if not title_key or title_key in seen_titles:
                continue

            seen_urls.add(url_key)
            seen_titles.add(title_key)
            unique_articles.append(art)

        # Sort latest articles first
        unique_articles.sort(key=lambda x: x.get("_dt", datetime.min.replace(tzinfo=timezone.utc)), reverse=True)

        # Apply recency window check
        filtered = [a for a in unique_articles if self.is_recent(a.get("_dt"))]
        target_count = min(15, self.max_articles)

        if len(filtered) < target_count:
            seen_u = {a["url"] for a in filtered}
            for a in unique_articles:
                if a["url"] not in seen_u:
                    filtered.append(a)
                    seen_u.add(a["url"])
                    if len(filtered) >= target_count:
                        break
        final_list = filtered

        # 8 Standard Schema Fields
        output = []
        for a in final_list[: self.max_articles]:
            record = {
                "url": a["url"],
                "title": a["title"],
                "summary": a.get("summary") or a["title"],
                "image_url": a.get("image_url") or "",
                "date": a.get("date") or datetime.now(timezone.utc).isoformat(),
                "source": self.TICKER,
                "language": a.get("language") or "en",
                "scraped_at": a.get("scraped_at") or datetime.now(timezone.utc).isoformat(),
            }
            output.append(record)

        return output


if __name__ == "__main__":
    scraper = MICCScraper(hours_limit=720, max_articles=20)
    results = scraper.scrape_headlines()

    print("\n" + "=" * 80)
    print(f"TERMINAL SCRAPING RESULTS: {scraper.SITE_NAME} ({scraper.TICKER})")
    print(f"Total Unique Articles Found: {len(results)}")
    print("=" * 80)

    for i, article in enumerate(results, 1):
        print(f"\n[{i}]")
        print("URL        :", article.get("url"))
        print("TITLE      :", article.get("title"))
        print("SUMMARY    :", article.get("summary"))
        print("IMAGE_URL  :", article.get("image_url"))
        print("DATE       :", article.get("date"))
        print("SOURCE     :", article.get("source"))
        print("LANGUAGE   :", article.get("language"))
        print("SCRAPED_AT :", article.get("scraped_at"))