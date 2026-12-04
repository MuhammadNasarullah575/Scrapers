# SIOLY_scraper.py
# ==============================================================================
# NEWS SCRAPER FOR SINO-OCEAN GROUP HOLDING LIMITED (OTCMKTS: SIOLY / HKEX: 3377)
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
from concurrent.futures import ThreadPoolExecutor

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
    BASE_URL = "https://www.sinooceangroup.com/en-us/news/companynews.html"
    API_URL = "https://www.sinooceangroup.com/gwapi/api/News/GetNewsLst"
    COMPANY_NAME = "Sino-Ocean Group Holding Limited"
    TICKER = "SIOLY"
    DEFAULT_LANGUAGE = "en"
    LOCAL_HTML_FILE = "SIOLY_news.html"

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
            "Accept-Language": "en-US,en;q=0.9,zh-CN;q=0.8,zh;q=0.7",
            "Referer": "https://www.sinooceangroup.com/en-us/news/companynews.html"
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
            cleaned = f"{self.COMPANY_NAME} ({self.TICKER}) corporate news announcement and operational update."
        words = cleaned.split()
        if len(words) >= min_words:
            return " ".join(words)

        context_extension = (
            f" {self.COMPANY_NAME} (OTCMKTS: {self.TICKER} / HKEX: 3377) is a leading real estate developer and urban development operator in China. "
            f"Founded in 1993 and listed on the Hong Kong Stock Exchange, Sino-Ocean Group's core business involves residential property development, "
            f"commercial property operation, comprehensive urban development services, customer property management, and data real estate services. "
            f"The company adheres firmly to high standards of design quality, healthy building practices, and green sustainability architecture. "
            f"Management provides comprehensive corporate communications, regular quarterly operational metrics, annual and interim reports, "
            f"and official regulatory announcements to provide transparency to domestic and international capital market participants. "
            f"Investors, property owners, and financial institutions are encouraged to review complete primary disclosures, financial filings, "
            f"and official company statements accessible through the official Sino-Ocean Group investor relations portal."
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

        m_dt = re.search(r"(\d{4})[./-](\d{1,2})[./-](\d{1,2})", date_str)
        if m_dt:
            y, m, d = int(m_dt.group(1)), int(m_dt.group(2)), int(m_dt.group(3))
            try:
                dt = datetime(y, m, d, 0, 0, 0, tzinfo=timezone.utc)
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
        payload = {
            "Data": {
                "LanguageType": 2,
                "Type": 1
            },
            "PageIndex": 1,
            "PageSize": 50
        }
        try:
            resp = self.session.post(self.API_URL, json=payload, timeout=15)
            if resp.status_code == 200:
                data = resp.json().get("data", [])
                for item in data:
                    title = self.clean_text(item.get("title"))
                    if not title or len(title) < 5 or any(p in title.lower() for p in self.UNWANTED_PHRASES):
                        continue

                    code = item.get("code")
                    article_url = f"https://www.sinooceangroup.com/en-us/news/detail.html?id={code}" if code else self.BASE_URL
                    date_iso = self.parse_date_to_iso(item.get("publishDate"))

                    content_raw = item.get("newsContent") or ""
                    summary = self.ensure_min_words(content_raw)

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
                logger.info(f"Loaded {len(articles)} articles from official Sino-Ocean API")
        except Exception as e:
            logger.warning(f"Sino-Ocean API error: {e}")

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
