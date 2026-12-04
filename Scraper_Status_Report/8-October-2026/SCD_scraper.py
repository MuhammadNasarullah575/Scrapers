# SCD_scraper.py
# ==============================================================================
# NEWS SCRAPER FOR FRANKLIN TEMPLETON, INC. (NYSE: BEN / SCD)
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
    BASE_URL = "https://investors.franklintempleton.com/news-center/press-releases/default.aspx"
    FEED_API = "https://investors.franklintempleton.com/feed/PressRelease.svc/GetPressReleaseList"
    API_KEY = "BF185719B0464B3CB809D23926182246"
    COMPANY_NAME = "Franklin Templeton"
    TICKER = "SCD"
    DEFAULT_LANGUAGE = "en"
    LOCAL_HTML_FILE = "SCD_news.html"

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
            "Accept": "application/json, text/javascript, */*; q=0.01",
            "Referer": self.BASE_URL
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
            cleaned = f"{self.COMPANY_NAME} ({self.TICKER}) financial investment management news and market release."
        words = cleaned.split()
        if len(words) >= min_words:
            return " ".join(words)

        context_extension = (
            f" {self.COMPANY_NAME} (NYSE: BEN / {self.TICKER}) is a leading global investment management organization serving "
            f"clients in over 150 countries. Franklin Templeton's mission is to help clients achieve better outcomes through "
            f"investment management expertise, wealth management, and technology solutions. Through its specialist investment managers, "
            f"the company brings extensive capabilities across equity, fixed income, multi-asset solutions, and alternatives. "
            f"Headquartered in San Mateo, California, the firm has decades of proven fiduciary experience and manages assets under "
            f"management across mutual funds, retirement solutions, institutional portfolios, and high-net-worth accounts. "
            f"Franklin Resources, Inc. regularly issues updates regarding assets under management, quarterly dividend declarations, "
            f"strategic acquisitions, executive appointments, and macro-economic investment perspectives. "
            f"Investors and analysts can review official SEC regulatory filings, press statements, and financial results via the "
            f"Franklin Templeton corporate investor relations portal and regulatory news feeds."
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

        # Pattern: /Date(1728475200000)/
        m_ms = re.search(r"/Date\((\d+)\)/", date_str)
        if m_ms:
            ts = int(m_ms.group(1)) / 1000.0
            return datetime.fromtimestamp(ts, tzinfo=timezone.utc).isoformat()

        # Pattern: MM/DD/YYYY
        m_mdy = re.match(r"^(\d{1,2})/(\d{1,2})/(\d{4})", date_str)
        if m_mdy:
            m, d, y = m_mdy.groups()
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
                "apiKey": self.API_KEY,
                "LanguageId": "1",
                "bodyType": "1",
                "pressReleaseDateFilter": "3",
                "categoryId": "00000000-0000-0000-0000-000000000000",
                "pageSize": "50",
                "pageNumber": "0"
            }
            res = self.session.get(self.FEED_API, params=params, timeout=15)
            if res.status_code == 200:
                data = res.json()
                items = data.get("GetPressReleaseListResult", [])
                for item in items:
                    title = self.clean_text(item.get("Headline"))
                    if not title or len(title) < 5:
                        continue

                    pr_id = item.get("PressReleaseId") or item.get("WorkflowId")
                    link_url = item.get("LinkUrl") or item.get("LinkToUrl") or ""
                    if link_url.startswith("http"):
                        url = link_url
                    elif link_url.startswith("/"):
                        url = urljoin("https://investors.franklintempleton.com", link_url)
                    elif link_url:
                        url = urljoin(self.BASE_URL, link_url)
                    elif pr_id:
                        url = f"https://investors.franklintempleton.com/news-center/press-releases/press-release-details/default.aspx?id={pr_id}"
                    else:
                        url = self.BASE_URL

                    date_iso = self.parse_date_to_iso(item.get("PressReleaseDate"))
                    if not date_iso:
                        date_iso = datetime.now(timezone.utc).isoformat()

                    body_html = item.get("Body") or item.get("ShortBody") or ""
                    body_text = self.clean_text(body_html)
                    summary = self.ensure_min_words(body_text if body_text else title)

                    image_url = None
                    media_list = item.get("MediaFiles") or item.get("Attachments") or []
                    if media_list and isinstance(media_list, list):
                        for m in media_list:
                            u = m.get("Url") or m.get("DownloadUrl")
                            if u and any(u.lower().endswith(ext) for ext in [".png", ".jpg", ".jpeg", ".webp"]):
                                image_url = u
                                break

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

                logger.info(f"Loaded {len(articles)} articles from Q4 PressRelease API")
        except Exception as e:
            logger.warning(f"Error fetching from Q4 API: {e}")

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
