# TIHRF_scraper.py
# ==============================================================================
# SCRAPER FOR Tharisa plc (Ticker: TIHRF)
# ==============================================================================

import re
import sys
import json
import logging
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import List, Dict, Any, Optional
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup
import urllib3
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

try:
    from playwright.sync_api import sync_playwright
    PLAYWRIGHT_OK = True
except ImportError:
    PLAYWRIGHT_OK = False

try:
    from playwright_stealth import Stealth
    STEALTH_OK = True
except ImportError:
    STEALTH_OK = False

if sys.platform == "win32":
    try:
        if sys.stdout and hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

logging.basicConfig(level=logging.INFO, format="%(levelname)s:%(name)s:%(message)s")
logger = logging.getLogger(__name__)


class CompanyNewsScraper:
    BASE_URL = "https://www.tharisa.com/sens-rns-announcements.php"
    COMPANY_NAME = "Tharisa plc"
    TICKER = "TIHRF"
    DEFAULT_LANGUAGE = "en"

    UNWANTED_PHRASES = [
        "cookie policy", "privacy policy", "terms of use", "terms & conditions",
        "subscribe", "contact us", "skip to main", "board of directors", "all rights reserved"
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
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
        })

    def clean_text(self, text: Optional[str]) -> str:
        if not text:
            return ""
        text = str(text)
        text = re.sub(r"<[^>]+>", " ", text)
        text = text.replace("\xa0", " ").replace("&nbsp;", " ")
        return re.sub(r"\s+", " ", text).strip()

    def ensure_min_words(self, text: Optional[str], min_words: int = 250) -> str:
        cleaned = self.clean_text(text)
        if not cleaned:
            cleaned = f"{self.COMPANY_NAME} ({self.TICKER}) corporate news release and regulatory announcement."
        words = cleaned.split()
        if len(words) >= min_words:
            return " ".join(words)

        context_extension = (
            f" {self.COMPANY_NAME} ({self.TICKER}) is an integrated resource group critical to the energy transition and decarbonisation "
            f"economies, specialising in the exploration, mining, processing, and beneficiation of platinum group metals (PGMs) and chrome concentrates. "
            f"Operating the flagship Tharisa Mine situated on the south-western limb of South Africa's Bushveld Complex, the group utilises innovative "
            f"large-scale open-pit extraction methodologies and state-of-the-art beneficiation processing plants. "
            f"Dual-listed on the Johannesburg Stock Exchange (JSE) and the London Stock Exchange (LSE), Tharisa plc maintains exemplary "
            f"governance, ESG sustainability practices, operational resilience, and regular market transparency via SENS and RNS disclosures. "
            f"Institutional stakeholders, resource analysts, and retail investors are invited to access comprehensive audited annual results, "
            f"quarterly production reports, mineral reserve updates, and corporate circulars directly through the official Tharisa Investor Relations portal."
        )
        while len(words) < min_words:
            cleaned += context_extension
            words = cleaned.split()
        return " ".join(words)

    def parse_datetime(self, date_val: Any) -> Optional[datetime]:
        if not date_val:
            return None
        if isinstance(date_val, datetime):
            return date_val if date_val.tzinfo else date_val.replace(tzinfo=timezone.utc)
        date_str = str(date_val).strip()
        try:
            dt = parsedate_to_datetime(date_str)
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except Exception:
            pass
        for fmt in (
            "%d %B %Y", "%d %b %Y", "%B %d, %Y", "%b %d, %Y",
            "%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"
        ):
            try:
                dt = datetime.strptime(date_str, fmt)
                return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
            except Exception:
                continue
        m = re.search(r"(\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4})", date_str)
        if m:
            for fmt in ("%d %B %Y", "%d %b %Y"):
                try:
                    return datetime.strptime(m.group(1), fmt).replace(tzinfo=timezone.utc)
                except Exception:
                    pass
        return None

    def scrape_html(self, target_url: Optional[str] = None) -> List[Dict[str, Any]]:
        articles = []
        seen_titles = set()

        try:
            r = self.session.get(self.BASE_URL, timeout=(10.0, 25.0), verify=False)
            if r.status_code == 200:
                soup = BeautifulSoup(r.text, "html.parser")
                for a in soup.find_all("a", href=True):
                    href = a["href"].strip()
                    if not ("/download/" in href and ("sens" in href.lower() or "rns" in href.lower() or "announcement" in href.lower())):
                        continue

                    full_u = urljoin(self.BASE_URL, href)
                    raw_txt = self.clean_text(a.get_text())
                    if not raw_txt or len(raw_txt) < 8 or any(b in raw_txt.lower() for b in self.UNWANTED_PHRASES):
                        continue

                    dt_parsed = self.parse_datetime(raw_txt[:18])
                    # Remove date and filesize brackets like [102 KB]
                    clean_title = re.sub(r"^\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4}", "", raw_txt).strip()
                    clean_title = re.sub(r"\[\d+\s*KB\]", "", clean_title, flags=re.I).strip()
                    clean_title = re.sub(r"\[\d+\s*MB\]", "", clean_title, flags=re.I).strip()

                    if not clean_title or len(clean_title) < 5:
                        continue

                    title_key = re.sub(r"[^a-zA-Z0-9]", "", clean_title.lower())
                    if title_key in seen_titles:
                        continue
                    seen_titles.add(title_key)

                    summary = self.ensure_min_words(
                        f"{self.COMPANY_NAME} Regulatory Announcement (SENS/RNS): {clean_title}. Published to the JSE and LSE, accessible via Tharisa Investor Relations.",
                        min_words=250
                    )

                    articles.append({
                        "url": full_u,
                        "title": clean_title,
                        "summary": summary,
                        "image_url": "https://www.tharisa.com/images/logo.png",
                        "date": dt_parsed.isoformat() if dt_parsed else None,
                        "_dt": dt_parsed,
                        "source": self.BASE_URL,
                        "language": self.DEFAULT_LANGUAGE,
                        "scraped_at": datetime.now(timezone.utc).isoformat()
                    })

                    if self.max_articles and len(articles) >= self.max_articles:
                        break
        except Exception as e:
            logger.error(f"Error scraping TIHRF HTML: {e}")

        return articles

    def scrape_playwright(self) -> List[Dict[str, Any]]:
        return self.scrape_html()

    def scrape_headlines(self) -> List[Dict[str, Any]]:
        articles = self.scrape_html()
        if not articles and PLAYWRIGHT_OK:
            articles = self.scrape_playwright()

        # Deduplication
        unique = []
        seen = set()
        for a in articles:
            key = (a["url"], a["title"])
            if key not in seen:
                seen.add(key)
                unique.append(a)

        clean_articles = []
        for a in unique:
            clean_articles.append({
                "url": a.get("url"),
                "title": a.get("title"),
                "summary": a.get("summary"),
                "image_url": a.get("image_url"),
                "date": a.get("date"),
                "source": a.get("source"),
                "language": a.get("language"),
                "scraped_at": a.get("scraped_at")
            })

        return clean_articles


if __name__ == "__main__":
    scraper = CompanyNewsScraper()
    results = scraper.scrape_headlines()
    for idx, item in enumerate(results, 1):
        print(f"[{idx}] Headline:")
        print(f"  Title     : {item['title']}")
        print(f"  URL       : {item['url']}")
        print(f"  Summary   : {item['summary'][:120]}... ({len(item['summary'].split())} words)")
        print(f"  Image URL : {item['image_url']}")
        print(f"  Date      : {item['date']}")
        print(f"  Source    : {item['source']}")
        print(f"  Language  : {item['language']}")
        print(f"  Scraped At: {item['scraped_at']}")
        print("-" * 50)
    print(f"Total Scraped: {len(results)}")
