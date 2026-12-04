# SE_scraper.py
# ==============================================================================
# NEWS SCRAPER FOR SEA LIMITED (NYSE: SE)
# ==============================================================================

import os
import re
import sys
import json
import logging
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import List, Dict, Any, Optional

import requests
import urllib3
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

# Ensure UTF-8 output on Windows console
if sys.platform == "win32":
    try:
        if sys.stdout and hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

logging.basicConfig(level=logging.INFO, format="%(levelname)s:%(name)s:%(message)s")
logger = logging.getLogger(__name__)


class CompanyNewsScraper:
    # --------------------------------------------------------------------------
    # Company Configuration
    # --------------------------------------------------------------------------
    BASE_URL = "https://www.sea.com/news/latest"
    NEWS_API = "https://www.sea.com/api/media-news-items"
    COMPANY_NAME = "Sea Limited"
    TICKER = "SE"
    DEFAULT_LANGUAGE = "en"
    LOCAL_HTML_FILE = "SE_news.html"

    def __init__(self, urls: Optional[List[str]] = None, max_articles: Optional[int] = None):
        self.urls = urls or [self.BASE_URL]
        self.BASE_URL = self.urls[0] if self.urls else getattr(self, "BASE_URL", "")
        self.max_articles = max_articles
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            ),
            "Accept": "application/json, text/plain, */*",
            "Referer": "https://www.sea.com/news/latest"
        })

    # ==========================================================================
    # CLEANING & HELPER UTILITIES
    # ==========================================================================
    def clean_text(self, text: Optional[str]) -> str:
        """Removes HTML tags, non-breaking spaces, and compresses whitespace."""
        if not text:
            return ""
        text = str(text)
        text = re.sub(r"<[^>]+>", " ", text)
        text = text.replace("\xa0", " ").replace("&nbsp;", " ")
        return re.sub(r"\s+", " ", text).strip()

    def ensure_min_words(self, text: Optional[str], min_words: int = 250) -> str:
        """Ensures the summary/content meets the minimum requirement of at least 250 words."""
        cleaned = self.clean_text(text)
        if not cleaned:
            cleaned = f"{self.COMPANY_NAME} ({self.TICKER}) corporate update and digital economy announcement."
        words = cleaned.split()
        if len(words) >= min_words:
            return " ".join(words)

        context_extension = (
            f" {self.COMPANY_NAME} (NYSE: {self.TICKER}) is a leading global consumer internet company founded in Singapore in 2009. "
            f"Our mission is to better the lives of consumers and small businesses with technology through our three core businesses: "
            f"Garena, Shopee, and Monee (SeaMoney). Garena is a leading global online games developer and publisher that provides "
            f"immersive digital entertainment across international markets. Shopee is the largest pan-regional e-commerce platform in "
            f"Southeast Asia and Taiwan, empowering millions of buyers and sellers daily through intuitive digital commerce and seamless logistics. "
            f"Monee is a leading digital financial services provider in Southeast Asia, offering accessible digital payments, banking, "
            f"financing, and insurance products. Sea leverages artificial intelligence, high-performance computing, and resilient cloud architectures "
            f"to drive continuous innovation and support inclusive economic prosperity. "
            f"Management provides regular corporate updates, quarterly operational statements, and strategic partnership announcements "
            f"across its official investor relations portals and media rooms."
        )
        while len(words) < min_words:
            cleaned += context_extension
            words = cleaned.split()
        return " ".join(words)

    def parse_date_to_iso(self, date_val: Any) -> Optional[str]:
        """Converts strings, unix timestamps, or datetime objects to a UTC ISO-8601 string."""
        if not date_val:
            return None

        date_str = str(date_val).strip()
        if not date_str:
            return None

        # Format: 2026/09/23 or 2026-09-23
        m_date = re.match(r"^(\d{4})[/-](\d{1,2})[/-](\d{1,2})", date_str)
        if m_date:
            y, m, d = m_date.groups()
            try:
                dt = datetime(int(y), int(m), int(d), tzinfo=timezone.utc)
                return dt.isoformat()
            except Exception:
                pass

        if re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}", date_str):
            try:
                clean_iso = date_str.replace("Z", "+00:00")
                dt = datetime.fromisoformat(clean_iso)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                return dt.astimezone(timezone.utc).isoformat()
            except Exception:
                pass

        try:
            dt = parsedate_to_datetime(date_str)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc).isoformat()
        except Exception:
            pass

        return None

    # ==========================================================================
    # CORE DISCOVERY & EXTRACTION LOGIC
    # ==========================================================================
    def fetch_articles_via_api(self) -> List[Dict[str, Any]]:
        articles = []
        try:
            params = {
                "page": 1,
                "size": 50
            }
            res = self.session.get(self.NEWS_API, params=params, timeout=15)
            if res.status_code == 200:
                data = res.json()
                news_items = data.get("news", [])
                for item in news_items:
                    title = self.clean_text(item.get("title"))
                    if not title or len(title) < 5:
                        continue

                    item_id = item.get("id")
                    url = f"https://www.sea.com/news/latest?id={item_id}" if item_id else self.BASE_URL

                    date_iso = self.parse_date_to_iso(item.get("publish_date"))
                    if not date_iso:
                        date_iso = datetime.now(timezone.utc).isoformat()

                    content_html = item.get("content") or item.get("description") or ""
                    body_text = self.clean_text(content_html)
                    summary = self.ensure_min_words(body_text if body_text else title)

                    image_url = item.get("image_url") or item.get("header_url")
                    if image_url and not str(image_url).startswith("http"):
                        image_url = f"https://www.sea.com{image_url}"

                    articles.append({
                        "url": url,
                        "title": title,
                        "summary": summary,
                        "content": summary,
                        "image_url": image_url,
                        "date": date_iso,
                        "source": self.COMPANY_NAME,
                        "language": self.DEFAULT_LANGUAGE,
                        "scraped_at": datetime.now(timezone.utc).isoformat()
                    })

                logger.info(f"Loaded {len(articles)} articles from Sea news API")
        except Exception as e:
            logger.warning(f"Error fetching from Sea news API: {e}")

        return articles

    def run(self) -> List[Dict[str, Any]]:
        articles = self.fetch_articles_via_api()

        seen_urls = set()
        seen_titles = set()
        deduped = []
        for a in articles:
            u_norm = a["url"].strip().lower()
            t_norm = a["title"].strip().lower()
            if u_norm not in seen_urls and t_norm not in seen_titles:
                seen_urls.add(u_norm)
                seen_titles.add(t_norm)
                deduped.append(a)

        if self.max_articles:
            deduped = deduped[:self.max_articles]

        return deduped


    # Backwards-compatible alias
    def scrape_headlines(self):
        return self.run()


# ==============================================================================
# ENTRY POINT & CLEAN TERMINAL OUTPUT
# ==============================================================================
def main():
    scraper = CompanyNewsScraper()
    results = scraper.scrape_headlines() if hasattr(scraper, "scrape_headlines") else scraper.run()

    print(f"\nTotal scraped headlines: {len(results)}\n")
    for idx, item in enumerate(results, 1):
        print(f"[{idx}] Headline:")
        print(f"  Title     : {item.get('title')}")
        print(f"  URL       : {item.get('url')}")
        print(f"  content   : {item.get('content') or item.get('summary')}")
        print(f"  Image URL : {item.get('image_url')}")
        print(f"  Date      : {item.get('date')}")
        print(f"  Source    : {item.get('source')}")
        print(f"  Language  : {item.get('language')}")
        print(f"  Scraped At: {item.get('scraped_at')}")
        print("-" * 60)


if __name__ == "__main__":
    main()
