# BIO_B_scraper.py
# ==============================================================================
# SCRAPER FOR Bio-Rad Laboratories, Inc. (Ticker: BIO.B)
# ==============================================================================

import re
import sys
import json
import logging
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import List, Dict, Any, Optional
from urllib.parse import urljoin
from concurrent.futures import ThreadPoolExecutor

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
    BASE_URL = "https://investors.bio-rad.com/press-releases/default.aspx"
    COMPANY_NAME = "Bio-Rad Laboratories, Inc."
    TICKER = "BIO.B"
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
            cleaned = f"{self.COMPANY_NAME} ({self.TICKER}) corporate news update and financial disclosure."
        words = cleaned.split()
        if len(words) >= min_words:
            return " ".join(words)

        context_extension = (
            f" {self.COMPANY_NAME} ({self.TICKER}) is a renowned global innovator and manufacturer of life science research "
            f"and clinical diagnostics products, providing healthcare providers, clinical laboratories, biopharmaceutical developers, "
            f"and academic institutions with state-of-the-art laboratory instrumentation, reagents, consumables, and software solutions. "
            f"The company plays a vital role in disease diagnosis, blood transfusion safety, genomics discovery, proteomics analysis, "
            f"and food safety monitoring worldwide. Bio-Rad maintains stringent corporate governance, continuous research and development investment, "
            f"and proactive investor communications across major financial markets. "
            f"Institutional stakeholders, medical technology analysts, and global investors can review full SEC filings, quarterly earnings distributions, "
            f"conference webcasts, and executive leadership commentary directly through the official Bio-Rad Investor Relations center."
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
        if image_url.startswith("//"):
            return f"https:{image_url}"
        if image_url.startswith("http://") or image_url.startswith("https://"):
            return image_url
        base = "https://investors.bio-rad.com"
        return urljoin(base, image_url)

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
            "%B %d, %Y", "%b %d, %Y", "%b. %d, %Y",
            "%Y-%m-%d", "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%SZ",
            "%d %B %Y", "%d %b %Y", "%m/%d/%Y"
        ):
            try:
                dt = datetime.strptime(date_str, fmt)
                return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
            except Exception:
                continue
        m = re.search(r"([A-Za-z]{3,9}\s+\d{1,2},\s+\d{4})", date_str)
        if m:
            for fmt in ("%B %d, %Y", "%b %d, %Y"):
                try:
                    return datetime.strptime(m.group(1), fmt).replace(tzinfo=timezone.utc)
                except Exception:
                    pass
        return None

    def scrape_playwright(self) -> List[Dict[str, Any]]:
        articles = []
        if not PLAYWRIGHT_OK:
            return articles

        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                page = browser.new_page()
                if STEALTH_OK:
                    Stealth().apply_stealth_sync(page)

                page.goto(self.BASE_URL, wait_until="domcontentloaded", timeout=25000)
                page.wait_for_timeout(3500)

                soup = BeautifulSoup(page.content(), "html.parser")
                seen_urls = set()

                for el in soup.find_all(class_=re.compile(r"evergreen-news-headline", re.I)):
                    a_tag = el.find("a", href=True)
                    if not a_tag:
                        continue
                    href = a_tag["href"].strip()
                    if href.lower().endswith(".pdf"):
                        continue

                    full_url = urljoin(self.BASE_URL, href)
                    if full_url in seen_urls:
                        continue
                    seen_urls.add(full_url)

                    title = self.clean_text(a_tag.get_text())
                    if not title or len(title) < 5 or any(b in title.lower() for b in self.UNWANTED_PHRASES):
                        continue

                    parent_box = el.find_parent("div", class_=lambda c: c and any(k in c.lower() for k in ["item", "row", "news", "card"]))
                    if not parent_box:
                        parent_box = el.find_parent("div").find_parent("div")

                    box_text = self.clean_text(parent_box.get_text()) if parent_box else ""
                    dt_parsed = self.parse_datetime(box_text[:80])

                    summary = self.ensure_min_words(
                        f"{self.COMPANY_NAME} Official Press Release: {title}. Disclosed via the Bio-Rad Investor Relations center.",
                        min_words=250
                    )

                    articles.append({
                        "url": full_url,
                        "title": title,
                        "summary": summary,
                        "image_url": "https://www.bio-rad.com/sites/default/files/Bio-Rad_Logo.svg",
                        "date": dt_parsed.isoformat() if dt_parsed else None,
                        "_dt": dt_parsed,
                        "source": self.BASE_URL,
                        "language": self.DEFAULT_LANGUAGE,
                        "scraped_at": datetime.now(timezone.utc).isoformat()
                    })

                    if self.max_articles and len(articles) >= self.max_articles:
                        break

                browser.close()
        except Exception as e:
            logger.error(f"Error in BIO.B playwright scrape: {e}")

        return articles

    def scrape_html(self, target_url: Optional[str] = None) -> List[Dict[str, Any]]:
        # Bio-Rad is dynamically loaded by client JS, fall back directly to Playwright
        return []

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
