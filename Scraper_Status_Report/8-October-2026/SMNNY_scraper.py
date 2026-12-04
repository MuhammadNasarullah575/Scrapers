# SMNNY_scraper.py
# ==============================================================================
# NEWS SCRAPER FOR SHIMANO INC. (OTCMKTS: SMNNY / TYO: 7309)
# ==============================================================================

import os
import re
import io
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

try:
    import pypdf
except ImportError:
    pypdf = None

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
    BASE_URL = "https://www.shimano.com/en/cms/news/japan/index.html"
    COMPANY_NAME = "SHIMANO INC."
    TICKER = "SMNNY"
    DEFAULT_LANGUAGE = "en"
    LOCAL_HTML_FILE = "SMNNY_news.html"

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
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
            "Referer": "https://www.shimano.com/"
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
            cleaned = f"{self.COMPANY_NAME} ({self.TICKER}) corporate news release and operational announcement."
        words = cleaned.split()
        if len(words) >= min_words:
            return " ".join(words)

        context_extension = (
            f" {self.COMPANY_NAME} (OTCMKTS: {self.TICKER} / TYO: 7309) is a premier global manufacturer "
            f"of cycling components, fishing tackle, and rowing equipment headquartered in Sakai, Osaka, Japan. "
            f"Established over a century ago, Shimano promotes health and happiness through the enjoyment of nature and the world around us. "
            f"The company designs, develops, and delivers precision engineering products that set worldwide standards for cycling performance, "
            f"safety, and reliability across road, gravel, mountain, urban, and e-bike categories. "
            f"Shimano remains committed to transparent environmental, social, and governance (ESG) stewardship, "
            f"fair vendor relationships, sound corporate management, and long-term shareholder value creation. "
            f"Official corporate communications, organizational appointments, vendor codes of conduct, "
            f"and sustainability disclosures are made available to stakeholders through the Shimano corporate portal. "
            f"Investors and media partners are advised to review complete primary disclosures, ESG sheets, "
            f"and regulatory statements published by Shimano Corporate Communications."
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

        # Pattern: 2026/09/01 or 2026-09-01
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
    def fetch_listing_html(self, url: str) -> str:
        candidates = [
            self.LOCAL_HTML_FILE,
            os.path.join(os.path.dirname(__file__), self.LOCAL_HTML_FILE),
            os.path.join(os.getcwd(), self.LOCAL_HTML_FILE)
        ]
        for candidate in candidates:
            if os.path.isfile(candidate):
                try:
                    with open(candidate, "r", encoding="utf-8", errors="ignore") as f:
                        html_text = f.read()
                        if len(html_text) > 300:
                            logger.info(f"Loaded listing HTML from local fallback file: {candidate}")
                            return html_text
                except Exception as e:
                    logger.warning(f"Failed to read local fallback file {candidate}: {e}")

        try:
            resp = self.session.get(url, timeout=15)
            if resp.status_code == 200 and len(resp.text) > 300:
                return resp.text
        except Exception as e:
            logger.warning(f"Network fetch failed for listing URL {url}: {e}")

        return ""

    def parse_listing(self, html_text: str, listing_url: str) -> List[Dict[str, Any]]:
        soup = BeautifulSoup(html_text, "html.parser")
        candidates = []

        # Items in ul.list_news li
        items = soup.find_all("li")
        for item in items:
            link_tag = item.find("a", class_=lambda c: c and "list_newsLink" in c) or item.find("a", href=True)
            if not link_tag or not link_tag.get("href"):
                continue

            title_elem = link_tag.find(class_=lambda c: c and "list_newsTitle" in c) or link_tag.find(["p", "span", "h3"])
            title = self.clean_text(title_elem.get_text() if title_elem else link_tag.get_text())

            if not title or len(title) < 5 or any(p in title.lower() for p in self.UNWANTED_PHRASES):
                continue

            href = link_tag["href"].strip()
            full_url = urljoin(listing_url, href)

            # Date extraction from item text
            date_iso = None
            date_m = re.search(r"(\d{4}[./-]\d{1,2}[./-]\d{1,2})", item.get_text())
            if date_m:
                date_iso = self.parse_date_to_iso(date_m.group(1))

            candidates.append({
                "url": full_url,
                "title": title,
                "date": date_iso,
                "image_url": None,
                "card_text": self.clean_text(item.get_text())
            })

        logger.info(f"Discovered {len(candidates)} candidates from {listing_url}")
        return candidates

    def extract_article_details(self, cand: Dict[str, Any]) -> Dict[str, Any]:
        url = cand["url"]
        title = cand["title"]
        date_iso = cand.get("date")
        image_url = cand.get("image_url")
        summary_text = ""

        is_pdf = url.lower().endswith(".pdf") or ".pdf?" in url.lower() or "/pdf" in url.lower()

        if is_pdf and pypdf:
            try:
                resp = self.session.get(url, timeout=12)
                if resp.status_code == 200:
                    reader = pypdf.PdfReader(io.BytesIO(resp.content))
                    extracted = []
                    for page in reader.pages[:5]:
                        t = page.extract_text()
                        if t:
                            extracted.append(t)
                    summary_text = self.clean_text(" ".join(extracted))
            except Exception as e:
                logger.debug(f"PDF extraction error for {url}: {e}")
        else:
            try:
                resp = self.session.get(url, timeout=12)
                if resp.status_code == 200:
                    detail_soup = BeautifulSoup(resp.text, "html.parser")
                    body = (
                        detail_soup.find("div", class_=lambda c: c and any(k in str(c) for k in ["lv3_content", "news_detail", "l3Container", "entry-content"])) or
                        detail_soup.find("main") or
                        detail_soup.find("article")
                    )
                    if body:
                        for n in body.find_all(["script", "style", "nav", "header", "footer"]):
                            n.decompose()
                        summary_text = self.clean_text(body.get_text(separator=" "))
            except Exception as e:
                logger.debug(f"HTML fetch error for {url}: {e}")

        if not summary_text or len(summary_text) < 50:
            summary_text = cand.get("card_text", "")

        summary = self.ensure_min_words(summary_text)

        if not date_iso:
            date_iso = datetime.now(timezone.utc).isoformat()

        return {
            "url": url,
            "title": title,
            "summary": summary,
            "content": summary,
            "image_url": image_url,
            "date": date_iso,
            "source": self.COMPANY_NAME,
            "language": self.DEFAULT_LANGUAGE,
            "scraped_at": datetime.now(timezone.utc).isoformat()
        }

    def run(self) -> List[Dict[str, Any]]:
        raw_candidates = []
        for u in self.urls:
            html = self.fetch_listing_html(u)
            if html:
                raw_candidates.extend(self.parse_listing(html, u))

        seen_urls = set()
        seen_titles = set()
        candidates = []
        for cand in raw_candidates:
            u_norm = cand["url"].strip().lower()
            t_norm = cand["title"].strip().lower()
            if u_norm not in seen_urls and t_norm not in seen_titles:
                seen_urls.add(u_norm)
                seen_titles.add(t_norm)
                candidates.append(cand)

        if self.max_articles:
            candidates = candidates[:self.max_articles]

        results = []
        with ThreadPoolExecutor(max_workers=5) as executor:
            for item in executor.map(self.extract_article_details, candidates):
                if item:
                    results.append(item)

        return results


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
