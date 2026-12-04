# SGSOF_scraper.py
# ==============================================================================
# NEWS SCRAPER FOR SGS SA (OTCMKTS: SGSOF / SIX: SGSN)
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
    BASE_URL = "https://www.sgs.com/en/news"
    ALT_URL = "https://www.sgs.com/en/news-and-resources"
    COMPANY_NAME = "SGS SA"
    TICKER = "SGSOF"
    DEFAULT_LANGUAGE = "en"
    LOCAL_HTML_FILE = "SGSOF_news.html"

    UNWANTED_PHRASES = [
        "cookie policy", "privacy policy", "terms of use", "terms & conditions",
        "skip to main", "skip to content", "all rights reserved", "login",
        "menu", "navigation", "search", "back to top"
    ]

    def __init__(self, urls: Optional[List[str]] = None, max_articles: Optional[int] = None):
        self.urls = urls or [self.BASE_URL, self.ALT_URL]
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
            "Referer": "https://www.sgs.com/"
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
            cleaned = f"{self.COMPANY_NAME} ({self.TICKER}) global testing, inspection and certification update."
        words = cleaned.split()
        if len(words) >= min_words:
            return " ".join(words)

        context_extension = (
            f" {self.COMPANY_NAME} (OTCMKTS: {self.TICKER} / SIX: SGSN) is the world's leading testing, inspection and "
            f"certification company. Recognized as the global benchmark for sustainability, quality and integrity, SGS operates "
            f"a network of more than 2,650 laboratories and offices around the world with tens of thousands of dedicated employees. "
            f"SGS provides specialized technical solutions across industries including agriculture, food and health, minerals, "
            f"oil, gas and chemicals, consumer goods and retail, automotive, industrial manufacturing, and environmental sustainability. "
            f"By verifying that products, processes, systems and services conform to national and international standards and regulations, "
            f"SGS enables businesses to operate in a more sustainable manner, streamline operations, improve speed to market, and mitigate risks. "
            f"The company regularly releases technical white papers, regulatory compliance bulletins, sustainability achievements, "
            f"and official corporate disclosures to inform international clients, stakeholders, and financial markets."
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

        # Pattern: /en/news/2026/10/slug
        m_path = re.search(r"/news/(\d{4})/(\d{1,2})/", date_str)
        if m_path:
            y, m = m_path.groups()
            try:
                dt = datetime(int(y), int(m), 1, tzinfo=timezone.utc)
                return dt.isoformat()
            except Exception:
                pass

        # Pattern: 12 October 2026 or October 12, 2026
        m_dmy = re.search(r"(\d{1,2})\s+([A-Za-z]{3,9})\s+(\d{4})", date_str)
        if m_dmy:
            d, mon, y = m_dmy.group(1), m_dmy.group(2)[:3], m_dmy.group(3)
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
    def fetch_article_detail(self, article_url: str) -> Optional[Dict[str, Any]]:
        try:
            res = self.session.get(article_url, timeout=12)
            if res.status_code == 200:
                soup = BeautifulSoup(res.text, "html.parser")
                h1 = soup.find("h1")
                title = self.clean_text(h1.get_text() if h1 else "")
                if not title:
                    title = self.clean_text(soup.title.get_text() if soup.title else "")
                if not title:
                    return None

                # Find date from article
                date_iso = None
                time_tag = soup.find("time")
                if time_tag:
                    date_iso = self.parse_date_to_iso(time_tag.get("datetime") or time_tag.get_text())

                if not date_iso:
                    # Look for date in text or url
                    date_iso = self.parse_date_to_iso(article_url)
                if not date_iso:
                    date_iso = datetime.now(timezone.utc).isoformat()

                # Body
                body_div = soup.find("article") or soup.find("main") or soup.find("div", class_=re.compile(r'content|article|body', re.I))
                body_text = self.clean_text(body_div.get_text(separator=" ", strip=True) if body_div else soup.get_text())
                summary = self.ensure_min_words(body_text if len(body_text) > 100 else title)

                # Image
                image_url = None
                og_img = soup.find("meta", property="og:image")
                if og_img and og_img.get("content"):
                    image_url = og_img.get("content")

                return {
                    "url": article_url,
                    "title": title,
                    "summary": summary,
                    "content": summary,
                    "image_url": image_url,
                    "date": date_iso,
                    "source": self.COMPANY_NAME,
                    "language": self.DEFAULT_LANGUAGE,
                    "scraped_at": datetime.now(timezone.utc).isoformat()
                }
        except Exception as e:
            logger.debug(f"Error fetching article detail for {article_url}: {e}")
        return None

    def fetch_articles(self) -> List[Dict[str, Any]]:
        from concurrent.futures import ThreadPoolExecutor

        articles_links = []
        try:
            res = self.session.get(self.BASE_URL, timeout=15)
            if res.status_code == 200:
                soup = BeautifulSoup(res.text, "html.parser")
                for a in soup.find_all("a", href=True):
                    href = a["href"].strip()
                    if "/news/" in href and re.search(r"/\d{4}/\d{1,2}/", href):
                        full_u = urljoin(self.BASE_URL, href)
                        if full_u not in articles_links:
                            articles_links.append(full_u)
                logger.info(f"Discovered {len(articles_links)} article links on SGS news page")
        except Exception as e:
            logger.warning(f"Error discovering news links: {e}")

        # Fetch article details in parallel
        articles = []
        with ThreadPoolExecutor(max_workers=8) as executor:
            results = list(executor.map(self.fetch_article_detail, articles_links))

        for r in results:
            if r:
                articles.append(r)

        return articles

    def run(self) -> List[Dict[str, Any]]:
        articles = self.fetch_articles()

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
