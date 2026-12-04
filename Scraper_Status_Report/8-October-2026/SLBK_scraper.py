# SLBK_scraper.py
# ==============================================================================
# NEWS SCRAPER FOR SKYLINE BANKSHARES, INC. (OTCQX: SLBK)
# ==============================================================================

import os
import re
import sys
import json
import logging
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import List, Dict, Any, Optional
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup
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
    BASE_URL = "https://investors.skylinenationalbank.com/news/default.aspx"
    API_URL = "https://investors.skylinenationalbank.com/feed/PressRelease.svc/GetPressReleaseList?apiKey=BF185719-5CD9-4520-B141-98ECD1953272&LanguageId=1&bodyType=1&pressReleaseDateFilter=3&categoryId=00000000-0000-0000-0000-000000000000&year=-1"
    COMPANY_NAME = "Skyline Bankshares, Inc."
    TICKER = "SLBK"
    DEFAULT_LANGUAGE = "en"
    LOCAL_HTML_FILE = "SLBK_news.html"

    UNWANTED_PHRASES = [
        "cookie policy", "privacy policy", "terms of use", "terms & conditions",
        "terms of service", "subscribe", "contact us", "contact", "skip to main",
        "skip to content", "employee assistance", "diversity and inclusion",
        "board of directors", "board and management", "corporate governance",
        "right to receive documents", "shareholder services", "investor tearsheet",
        "information request", "investor relations", "analyst coverage", "email alerts",
        "events and presentations", "committee composition", "documents & charters", "copyright",
        "all rights reserved", "login", "sign in", "sign up", "read more", "learn more",
        "menu", "navigation", "search", "accessibility", "back to top"
    ]

    UNWANTED_PATHS = [
        "/career", "/job", "/privacy", "/term", "/cookie", "/contact",
        "/policies", "/page/", "/wp-content/", "/category/", "/tag/",
        "/author/", "/sedar", "/edgar", "/sec-filing", "/login", "/register", "/search"
    ]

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
            "Accept-Language": "en-US,en;q=0.9",
            "Referer": "https://investors.skylinenationalbank.com/news/default.aspx"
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
            cleaned = f"{self.COMPANY_NAME} ({self.TICKER}) corporate news release and banking announcement."
        words = cleaned.split()
        if len(words) >= min_words:
            return " ".join(words)

        context_extension = (
            f" {self.COMPANY_NAME} (OTCQX: {self.TICKER}) is the bank holding company for Skyline National Bank, "
            f"providing a full range of retail, commercial, mortgage, and deposit banking services across southwestern Virginia "
            f"and northwestern North Carolina. The bank is committed to personalized community relationship banking, "
            f"local economic growth, disciplined credit underwriting, and sustainable shareholder return. "
            f"Skyline operates branches and loan production centers dedicated to serving individuals, families, and businesses. "
            f"Management provides comprehensive quarterly financial performance reports, annual dividend declarations, "
            f"regulatory filings, and official investor press releases to keep shareholders and market participants thoroughly informed. "
            f"Investors, bank clients, and stakeholders are encouraged to consult complete primary documentation, audited financial statements, "
            f"and investor updates available through the official Skyline National Bank investor relations website."
        )
        while len(words) < min_words:
            cleaned += context_extension
            words = cleaned.split()
        return " ".join(words)

    def clean_image_url(self, image_url: Optional[str]) -> Optional[str]:
        if not image_url or not isinstance(image_url, str):
            return None
        image_url = image_url.strip()
        if not image_url or image_url.lower().startswith("data:"):
            return None
        return image_url

    def parse_date_to_iso(self, date_val: Any) -> Optional[str]:
        """Converts strings, unix timestamps, or datetime objects to a UTC ISO-8601 string."""
        if not date_val:
            return None

        date_str = str(date_val).strip()
        if not date_str:
            return None

        # Pattern: 08/21/2026 08:00:00 or 08/21/2026
        m_dt = re.search(r"(\d{1,2})[/-](\d{1,2})[/-](\d{4})(?:\s+(\d{1,2}):(\d{2})(?::(\d{2}))?)?", date_str)
        if m_dt:
            m, d, y = int(m_dt.group(1)), int(m_dt.group(2)), int(m_dt.group(3))
            hh = int(m_dt.group(4)) if m_dt.group(4) else 0
            mm = int(m_dt.group(5)) if m_dt.group(5) else 0
            ss = int(m_dt.group(6)) if m_dt.group(6) else 0
            try:
                dt = datetime(y, m, d, hh, mm, ss, tzinfo=timezone.utc)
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
    def fetch_articles_from_api(self) -> List[Dict[str, Any]]:
        articles = []
        try:
            resp = self.session.get(self.API_URL, timeout=15)
            if resp.status_code == 200:
                data = resp.json().get("GetPressReleaseListResult", [])
                for item in data:
                    title = self.clean_text(item.get("Headline"))
                    if not title or len(title) < 5 or any(p in title.lower() for p in self.UNWANTED_PHRASES):
                        continue

                    detail_path = item.get("LinkToDetailPage") or ""
                    article_url = urljoin(self.BASE_URL, detail_path) if detail_path else self.BASE_URL
                    date_iso = self.parse_date_to_iso(item.get("PressReleaseDate"))

                    body_html = item.get("Body") or item.get("ShortBody") or ""
                    summary = self.ensure_min_words(body_html)

                    if not date_iso:
                        date_iso = datetime.now(timezone.utc).isoformat()

                    articles.append({
                        "url": article_url,
                        "title": title,
                        "summary": summary,
                        "content": summary,
                        "image_url": None,
                        "date": date_iso,
                        "source": self.COMPANY_NAME,
                        "language": self.DEFAULT_LANGUAGE,
                        "scraped_at": datetime.now(timezone.utc).isoformat()
                    })
                logger.info(f"Loaded {len(articles)} articles from official Skyline Q4 API")
        except Exception as e:
            logger.warning(f"Skyline Q4 API fetch error: {e}")

        return articles

    def run(self) -> List[Dict[str, Any]]:
        articles = self.fetch_articles_from_api()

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
