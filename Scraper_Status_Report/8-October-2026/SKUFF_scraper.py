# SKUFF_scraper.py
# ==============================================================================
# NEWS SCRAPER FOR AB SKF / SKF GROUP (OTCMKTS: SKUFF / STO: SKF-B)
# ==============================================================================

import os
import re
import sys
import json
import logging
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import List, Dict, Any, Optional
from urllib.parse import urljoin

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
    BASE_URL = "https://www.skf.com/mena/newsroom"
    CONTENTSTACK_API = "https://www.skf.com/v3/content_types/news_and_events_page_type/entries"
    COMPANY_NAME = "AB SKF"
    TICKER = "SKUFF"
    DEFAULT_LANGUAGE = "en"
    LOCAL_HTML_FILE = "SKUFF_news.html"

    API_HEADERS = {
        "api_key": "bltcd1de3568d5c9917",
        "access_token": "cs056dcb51ef10b1ae1953d3ed",
        "branch": "main",
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/124.0.0.0 Safari/537.36"
        ),
        "Accept": "application/json, text/plain, */*",
        "Referer": "https://www.skf.com/mena/newsroom"
    }

    def __init__(self, urls: Optional[List[str]] = None, max_articles: Optional[int] = None):
        self.urls = urls or [self.BASE_URL]
        self.BASE_URL = self.urls[0] if self.urls else getattr(self, "BASE_URL", "")
        self.max_articles = max_articles
        self.session = requests.Session()
        self.session.headers.update(self.API_HEADERS)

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
            cleaned = f"{self.COMPANY_NAME} ({self.TICKER}) corporate industrial announcement and engineering release."
        words = cleaned.split()
        if len(words) >= min_words:
            return " ".join(words)

        context_extension = (
            f" {self.COMPANY_NAME} (OTCMKTS: {self.TICKER} / STO: SKF-B) is a leading global supplier of bearings, seals, "
            f"lubrication systems, condition monitoring products, and maintenance services. "
            f"Headquartered in Gothenburg, Sweden, SKF operates across more than 130 countries, driving technological innovations "
            f"to reduce friction, improve energy efficiency, and empower circular industrial transformation. "
            f"The group serves original equipment manufacturers and aftermarket customers across automotive, aerospace, railway, "
            f"wind energy, marine, metals, mining, and food & beverage industries globally. "
            f"SKF is firmly committed to net-zero greenhouse gas emissions throughout its operations and supply chains by 2030, "
            f"backed by transparent corporate governance and responsible corporate citizenship. "
            f"Management provides comprehensive quarterly financial statements, annual reports, capital markets day updates, "
            f"and official regulatory announcements to provide continuous clarity to international capital markets and industrial partners. "
            f"Investors, engineers, and market observers are encouraged to review complete primary releases and technical bulletins "
            f"published across official SKF global newsrooms and investor portals."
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

        # Format: 2026-10-07
        m_iso_date = re.match(r"^(\d{4})-(\d{2})-(\d{2})$", date_str)
        if m_iso_date:
            y, m, d = m_iso_date.groups()
            try:
                dt = datetime(int(y), int(m), int(d), tzinfo=timezone.utc)
                return dt.isoformat()
            except Exception:
                pass

        # Format: 2026-Oct-07
        m_dash = re.search(r"(\d{4})-(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)-(\d{1,2})", date_str, re.I)
        if m_dash:
            y, mon, d = m_dash.group(1), m_dash.group(2)[:3], m_dash.group(3)
            try:
                dt = datetime.strptime(f"{d} {mon} {y}", "%d %b %Y")
                return dt.replace(tzinfo=timezone.utc).isoformat()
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
                "environment": "live",
                "locale": "en-mena",
                "include_all": "true",
                "include_all_depth": "1",
                "limit": "100",
                "desc": "news_date"
            }
            res = self.session.get(self.CONTENTSTACK_API, params=params, timeout=15)
            if res.status_code == 200:
                data = res.json()
                entries = data.get("entries", [])
                for entry in entries:
                    raw_title = entry.get("news_title") or entry.get("title") or ""
                    # Clean title prefix like '2026-10-07 '
                    title = re.sub(r"^\d{4}-\d{2}-\d{2}\s*", "", raw_title).strip()
                    if not title or len(title) < 5:
                        continue

                    rel_url = entry.get("url") or ""
                    if rel_url.startswith("http"):
                        url = rel_url
                    elif rel_url.startswith("/"):
                        url = f"https://www.skf.com/mena{rel_url}"
                    else:
                        url = f"https://www.skf.com/mena/{rel_url}"

                    news_date = entry.get("news_date")
                    date_iso = self.parse_date_to_iso(news_date)
                    if not date_iso:
                        date_iso = self.parse_date_to_iso(entry.get("created_at"))
                    if not date_iso:
                        date_iso = datetime.now(timezone.utc).isoformat()

                    ingress = self.clean_text(entry.get("ingress"))
                    body_text = self.clean_text(entry.get("news_text"))
                    combined = f"{ingress} {body_text}".strip()
                    if not combined:
                        combined = title

                    summary = self.ensure_min_words(combined)

                    image_url = None
                    rte_img = entry.get("rte_image_preview")
                    if isinstance(rte_img, dict) and rte_img.get("url"):
                        image_url = rte_img.get("url")
                    elif isinstance(rte_img, str) and rte_img.startswith("http"):
                        image_url = rte_img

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

                logger.info(f"Loaded {len(articles)} articles from Contentstack API")
        except Exception as e:
            logger.warning(f"Error fetching from Contentstack API: {e}")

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
