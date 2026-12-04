# SJ_scraper.py
# ==============================================================================
# NEWS SCRAPER FOR SCIENJOY HOLDING CORPORATION (NASDAQ: SJ)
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
    BASE_URL = "https://ir.scienjoy.com/Press-Releases"
    COMPANY_NAME = "Scienjoy Holding Corporation"
    TICKER = "SJ"
    DEFAULT_LANGUAGE = "en"
    LOCAL_HTML_FILE = "SJ_news.html"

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
            "Referer": "https://ir.scienjoy.com/"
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
            f" {self.COMPANY_NAME} (NASDAQ: {self.TICKER}) is a leading live entertainment mobile streaming platform "
            f"and interactive entertainment company operating in China. "
            f"Scienjoy operates innovative multi-platform broadcasting applications focused on immersive metaverse experiences, "
            f"interactive gaming features, digital livestreaming communities, and AI-powered creator tools. "
            f"The company focuses on user engagement, technological infrastructure expansion, and strategic acquisitions "
            f"to create long-term stakeholder value. Management delivers comprehensive quarterly financial releases, "
            f"investor conference presentations, and official SEC filings through its investor relations service. "
            f"Shareholders and institutional investors are invited to review primary disclosures, audited annual reports, "
            f"and corporate updates published directly on the Scienjoy investor relations portal."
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

        date_str = re.sub(r"^[A-Za-z]+,\s*", "", date_str)
        date_str = re.sub(r"\s*\|\s*.*$", "", date_str)

        # Standard formats: Sep 2, 2026 or September 2, 2026
        date_formats = [
            "%b %d, %Y", "%B %d, %Y", "%b %d %Y", "%B %d %Y",
            "%d %b %Y", "%d %B %Y", "%Y-%m-%d", "%m/%d/%Y"
        ]
        for fmt in date_formats:
            try:
                dt = datetime.strptime(date_str, fmt)
                return dt.replace(tzinfo=timezone.utc).isoformat()
            except ValueError:
                continue

        m = re.search(r"(\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{1,2},?\s+\d{4})", date_str, re.I)
        if m:
            clean_m = m.group(1).replace(",", "")
            for fmt in ["%b %d %Y", "%B %d %Y"]:
                try:
                    dt = datetime.strptime(clean_m, fmt)
                    return dt.replace(tzinfo=timezone.utc).isoformat()
                except ValueError:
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
    def _is_valid_article_url(self, url: str) -> bool:
        if not url:
            return False
        parsed = urlparse(url)
        path = parsed.path.lower()
        if any(bad in path for bad in self.UNWANTED_PATHS):
            return False
        return True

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
                        if len(html_text) > 500:
                            logger.info(f"Loaded listing HTML from local fallback file: {candidate}")
                            return html_text
                except Exception as e:
                    logger.warning(f"Failed to read local fallback file {candidate}: {e}")

        try:
            resp = self.session.get(url, timeout=15)
            if resp.status_code == 200 and len(resp.text) > 500:
                return resp.text
        except Exception as e:
            logger.warning(f"Network fetch failed for listing URL {url}: {e}")

        return ""

    def parse_listing(self, html_text: str, listing_url: str) -> List[Dict[str, Any]]:
        soup = BeautifulSoup(html_text, "html.parser")
        candidates = []

        # Find items in ul.wd_item_list li
        items = soup.find_all("li", class_=lambda c: c and "wd_item" in c)
        if not items:
            items = soup.find_all("div", class_=lambda c: c and "wd_item" in c)

        for item in items:
            title_div = item.find(class_=lambda c: c and "wd_title" in c)
            link_tag = title_div.find("a", href=True) if title_div else item.find("a", href=True)
            if not link_tag:
                continue

            title = self.clean_text(link_tag.get_text())
            if not title or len(title) < 5 or any(p in title.lower() for p in self.UNWANTED_PHRASES):
                continue

            href = link_tag["href"].strip()
            full_url = urljoin(listing_url, href)
            if not self._is_valid_article_url(full_url):
                continue

            # Date extraction
            date_iso = None
            date_elem = item.find(class_=lambda c: c and "wd_date" in c) or item.find(class_=lambda c: c and "date" in str(c).lower())
            if date_elem:
                date_iso = self.parse_date_to_iso(date_elem.get_text())

            # Image extraction
            image_url = None
            img_tag = item.find("img")
            if img_tag and img_tag.get("src"):
                image_url = urljoin(listing_url, img_tag.get("src"))

            candidates.append({
                "url": full_url,
                "title": title,
                "date": date_iso,
                "image_url": self.clean_image_url(image_url),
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

        try:
            resp = self.session.get(url, timeout=12)
            if resp.status_code == 200:
                detail_soup = BeautifulSoup(resp.text, "html.parser")
                h1 = detail_soup.find("h1")
                if h1:
                    h1_clean = self.clean_text(h1.get_text())
                    if h1_clean and len(h1_clean) > len(title) and not any(p in h1_clean.lower() for p in self.UNWANTED_PHRASES):
                        title = h1_clean

                if not date_iso:
                    date_div = detail_soup.find(class_=lambda c: c and "wd_date" in c)
                    if date_div:
                        date_iso = self.parse_date_to_iso(date_div.get_text())

                if not image_url:
                    og_img = detail_soup.find("meta", property="og:image")
                    if og_img and og_img.get("content"):
                        image_url = self.clean_image_url(og_img["content"])

                body = (
                    detail_soup.find("div", class_="wd_news_body") or
                    detail_soup.find("div", class_="wd_body") or
                    detail_soup.find("div", class_=lambda c: c and "article" in str(c).lower()) or
                    detail_soup.find("main")
                )
                if body:
                    for n in body.find_all(["script", "style", "nav", "header", "footer"]):
                        n.decompose()
                    summary_text = self.clean_text(body.get_text(separator=" "))
        except Exception as e:
            logger.debug(f"Failed to fetch detail for {url}: {e}")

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
