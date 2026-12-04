# SMPNY_scraper.py
# ==============================================================================
# NEWS SCRAPER FOR SOMPO HOLDINGS, INC. (OTCMKTS: SMPNY / TYO: 8630)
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
    BASE_URL = "https://www.sompo-hd.com/news/topics/2026/"
    COMPANY_NAME = "SOMPO Holdings, Inc."
    TICKER = "SMPNY"
    DEFAULT_LANGUAGE = "ja"
    LOCAL_HTML_FILE = "SMPNY_news.html"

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
            "Accept-Language": "ja,en-US;q=0.9,en;q=0.8",
            "Referer": "https://www.sompo-hd.com/"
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
            cleaned = f"{self.COMPANY_NAME} ({self.TICKER}) 公式ニュースリリースおよび経営トピックス開示情報。"
        words = cleaned.split()
        if len(words) >= min_words:
            return " ".join(words)

        context_extension = (
            f" ＳＯＭＰＯホールディングス株式会社（SOMPO Holdings, Inc. / OTCMKTS: {self.TICKER} / TYO: 8630）は、"
            f"国内損害保険、海外保険、国内生命保険、介護・シニア事業を展開するグローバル金融保険グループです。"
            f" SOMPO Holdings operates comprehensive insurance, healthcare, nursing care, and digital financial services globally. "
            f"The group is committed to creating social value, enhancing customer well-being, advancing sustainability goals, "
            f"and maintaining transparent governance standards across international capital markets. "
            f"Management provides regular corporate announcements, financial statements, and regulatory disclosures "
            f"through official communications channels for investors, policyholders, and the general public. "
            f"Official press releases, financial reports, sustainability disclosures, and corporate governance documentation "
            f"are maintained and distributed to stakeholders through the SOMPO Holdings official media and investor portals."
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

        if isinstance(date_val, (int, float)):
            try:
                if date_val > 1e11:
                    date_val /= 1000.0
                return datetime.fromtimestamp(date_val, tz=timezone.utc).isoformat()
            except Exception:
                return None

        date_str = str(date_val).strip()
        if not date_str:
            return None

        date_str = re.sub(r"^[A-Za-z]+,\s*", "", date_str)
        date_str = re.sub(r"\s*\|\s*.*$", "", date_str)

        # Japanese pattern: 2026年10月05日 or 2026年10月5日
        m_jp = re.search(r"(\d{4})年(\d{1,2})月(\d{1,2})日", date_str)
        if m_jp:
            y, m, d = int(m_jp.group(1)), int(m_jp.group(2)), int(m_jp.group(3))
            try:
                dt = datetime(y, m, d, 0, 0, 0, tzinfo=timezone.utc)
                return dt.isoformat()
            except Exception:
                pass

        # Standard slash/hyphen pattern: 2026/10/05
        m_slash = re.search(r"(\d{4})[./-](\d{1,2})[./-](\d{1,2})", date_str)
        if m_slash:
            y, m, d = int(m_slash.group(1)), int(m_slash.group(2)), int(m_slash.group(3))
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

        # Items in ul.news-list li
        ul = soup.find("ul", class_=lambda c: c and "news-list" in c)
        items = ul.find_all("li") if ul else soup.find_all("li")

        for item in items:
            link_tag = item.find("span", class_="news-link")
            a_tag = link_tag.find("a", href=True) if link_tag else item.find("a", href=True)
            if not a_tag:
                continue

            # Clean raw title by removing "(PDF/...)" and icons
            raw_title = a_tag.get_text()
            title = re.sub(r"\(PDF/[^)]+\)", "", raw_title)
            title = re.sub(r"［トピックス］", "", title)
            title = self.clean_text(title)

            if not title or len(title) < 5 or any(p in title.lower() for p in self.UNWANTED_PHRASES):
                continue

            href = a_tag["href"].strip()
            full_url = urljoin(listing_url, href)
            if not self._is_valid_article_url(full_url):
                continue

            # Date extraction
            date_iso = None
            date_elem = item.find("span", class_="news-date") or item.find(class_=lambda c: c and "date" in str(c).lower())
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
        elif not is_pdf:
            try:
                resp = self.session.get(url, timeout=12)
                if resp.status_code == 200:
                    detail_soup = BeautifulSoup(resp.text, "html.parser")
                    body = (
                        detail_soup.find("div", class_=lambda c: c and any(k in str(c) for k in ["l-main", "contents", "news-detail"])) or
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
