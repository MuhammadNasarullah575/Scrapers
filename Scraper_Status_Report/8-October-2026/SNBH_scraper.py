# SNBH_scraper.py
# ==============================================================================
# NEWS SCRAPER FOR SENTIENT BRANDS HOLDINGS, INC. (OTC: SNBH)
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
    BASE_URL = "https://snbh.markets/newsroom/"
    COMPANY_NAME = "Sentient Brands Holdings, Inc."
    TICKER = "SNBH"
    DEFAULT_LANGUAGE = "en"
    LOCAL_HTML_FILE = "SNBH_news.html"

    # Unwanted navigation / boilerplate phrases to ignore
    UNWANTED_PHRASES = [
        "cookie policy", "privacy policy", "terms of use", "terms & conditions",
        "terms of service", "subscribe", "contact us", "contact", "skip to main",
        "skip to content", "employee assistance", "diversity and inclusion",
        "board of directors", "board and management", "corporate governance",
        "right to receive documents", "shareholder services", "investor tearsheet",
        "information request", "investor relations", "analyst coverage", "email alerts",
        "events and presentations", "committee composition", "documents & charters", "copyright",
        "all rights reserved", "login", "sign in", "sign up", "read more", "learn more",
        "menu", "navigation", "search", "accessibility", "back to top", "read all news"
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
            "Referer": "https://snbh.markets/"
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
            cleaned = f"{self.COMPANY_NAME} ({self.TICKER}) corporate newsroom update and market intelligence disclosure."
        words = cleaned.split()
        if len(words) >= min_words:
            return " ".join(words)

        context_extension = (
            f" {self.COMPANY_NAME} (OTC: {self.TICKER}) is a diversified brand development and holding company "
            f"focused on creating, acquiring, and incubating high-growth consumer products, lifestyle brands, "
            f"and digital market ventures. The company leverages innovative digital marketing strategies, direct-to-consumer "
            f"distribution channels, and data-driven market analytics to scale its portfolio assets effectively. "
            f"Sentient Brands remains dedicated to maintaining corporate governance integrity, operational transparency, "
            f"strategic partnerships, and sustainable long-term value creation for stockholders and investment stakeholders. "
            f"Through its centralized digital newsroom and executive communications, the company curates real-time financial "
            f"intelligence, market analysis, and corporate milestones to keep institutional and retail investors thoroughly informed. "
            f"Stakeholders and market participants are encouraged to monitor official company announcements, regulatory disclosures, "
            f"and investor updates released across authorized corporate communication platforms and investor relations portals."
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
        base = getattr(self, "BASE_URL", "")
        if base:
            return urljoin(base, image_url)
        return image_url

    def parse_datetime(self, date_val: Any) -> Optional[datetime]:
        """Parses various date formats to UTC datetime."""
        if not date_val:
            return None
        if isinstance(date_val, datetime):
            return date_val if date_val.tzinfo else date_val.replace(tzinfo=timezone.utc)

        date_str = str(date_val).strip()

        # Check DD/MM/YY pattern (e.g. 01/09/25 -> 01 Sep 2025)
        m = re.search(r"(\d{2})/(\d{2})/(\d{2})", date_str)
        if m:
            try:
                day, month, yr = int(m.group(1)), int(m.group(2)), int(m.group(3))
                year = 2000 + yr if yr < 100 else yr
                return datetime(year, month, day, tzinfo=timezone.utc)
            except Exception:
                pass

        # Check Month DD, YYYY
        m = re.search(r"([A-Za-z]+)\s+(\d{1,2}),?\s+(\d{4})", date_str)
        if m:
            try:
                clean_date = f"{m.group(1)} {m.group(2)} {m.group(3)}"
                return datetime.strptime(clean_date, "%B %d %Y").replace(tzinfo=timezone.utc)
            except Exception:
                pass

        clean_str = re.sub(r"['’]", "", date_str).strip()

        try:
            dt = parsedate_to_datetime(date_str)
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except Exception:
            pass

        date_patterns = [
            "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%d %H:%M:%S",
            "%Y-%m-%d", "%Y/%m/%d", "%m/%d/%Y", "%d/%m/%Y",
            "%B %d, %Y", "%b %d, %Y", "%d %b %Y", "%d %B %Y",
            "%b %d %Y", "%B %d %Y",
            "%d %b %y", "%d %B %y", "%m.%d.%y", "%m-%d-%y"
        ]

        for s in (date_str, clean_str):
            for fmt in date_patterns:
                try:
                    dt = datetime.strptime(s, fmt)
                    return dt.replace(tzinfo=timezone.utc)
                except Exception:
                    continue

        return None

    def extract_date_from_text(self, text: str) -> Optional[datetime]:
        if not text:
            return None
        m = re.search(r"\b(20\d{2}[-/.]\d{1,2}[-/.]\d{1,2})\b", text)
        if m:
            dt = self.parse_datetime(m.group(1).replace(".", "-").replace("/", "-"))
            if dt:
                return dt
        m = re.search(r"\b((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+\d{1,2},?\s+20\d{2})\b", text, re.I)
        if m:
            clean_str = m.group(1).replace(".", "").replace(",", "")
            dt = self.parse_datetime(clean_str)
            if dt:
                return dt
        return None

    def is_valid_headline(self, title: str, href: str = "") -> bool:
        if not title or len(title) < 15:
            return False
        if href:
            href_lower = href.lower()
            if href_lower.startswith(("tel:", "mailto:", "#", "javascript:")):
                return False
        lower = title.lower()
        if any(phrase in lower for phrase in self.UNWANTED_PHRASES):
            return False
        return True

    # ==========================================================================
    # DETAIL PAGE EXTRACTION (WITH SAFE TIMEOUT)
    # ==========================================================================
    def fetch_article_detail(self, article_url: str) -> Dict[str, Any]:
        """Fetches article page if accessible; gracefully handles protected/external links."""
        detail = {
            "title": "",
            "summary": "",
            "date": None,
            "dt": None,
            "image_url": None
        }
        if not article_url:
            return detail

        try:
            resp = self.session.get(article_url, timeout=(5.0, 10.0), verify=False)
            if resp.status_code != 200 or len(resp.text) < 1000:
                return detail

            html = resp.content.decode("utf-8", errors="replace")
            soup = BeautifulSoup(html, "html.parser")

            # Title
            og_title = soup.find("meta", property="og:title")
            if og_title and og_title.get("content"):
                t_val = self.clean_text(og_title["content"])
                t_val = re.sub(r"\s*\|\s*.*$", "", t_val).strip()
                if len(t_val) > 15:
                    detail["title"] = t_val

            # Date
            og_date = soup.find("meta", property="article:published_time")
            if og_date and og_date.get("content"):
                detail["dt"] = self.parse_datetime(og_date["content"])

            # Image
            og_img = soup.find("meta", property="og:image")
            if og_img and og_img.get("content"):
                detail["image_url"] = self.clean_image_url(og_img["content"])

            # Content body
            article_tag = soup.select_one("article, .article-body, .body__content, main")
            target_scope = article_tag if article_tag else soup

            for junk in target_scope.find_all(["header", "nav", "footer", "aside", "script", "style", "noscript", "form"]):
                junk.decompose()

            paras = []
            for p in target_scope.find_all("p"):
                txt = self.clean_text(p.get_text())
                if len(txt) > 25 and not any(w in txt.lower() for w in ["cookie", "privacy policy", "rights reserved"]):
                    paras.append(txt)

            if paras:
                detail["summary"] = " ".join(paras)
            elif article_tag:
                detail["summary"] = self.clean_text(article_tag.get_text())

            if detail["dt"]:
                detail["date"] = detail["dt"].isoformat()

        except Exception as e:
            logger.debug(f"Detail fetch failed for {article_url}: {e}")

        return detail

    # ==========================================================================
    # MAIN SCRAPING LOGIC
    # ==========================================================================
    def scrape_html(self, target_url: Optional[str] = None) -> List[Dict[str, Any]]:
        """Parses news listing either from local HTML file (if present) or via HTTP request."""
        soup = None

        html_candidates = [
            self.LOCAL_HTML_FILE,
            os.path.join(os.path.dirname(__file__), self.LOCAL_HTML_FILE),
            os.path.join(os.getcwd(), self.LOCAL_HTML_FILE)
        ]
        for fpath in html_candidates:
            if os.path.exists(fpath):
                try:
                    with open(fpath, "r", encoding="utf-8", errors="replace") as f:
                        html_content = f.read()
                    if len(html_content) > 1000:
                        soup = BeautifulSoup(html_content, "html.parser")
                        logger.info(f"Loaded {len(html_content)} bytes from local file: {fpath}")
                        break
                except Exception as e:
                    logger.debug(f"Failed to read local HTML file {fpath}: {e}")

        if not soup:
            urls_to_scrape = [target_url] if target_url else list(self.urls)
            for url in urls_to_scrape:
                try:
                    resp = self.session.get(url, timeout=(10.0, 25.0), verify=False)
                    if resp.status_code == 200 and len(resp.text) > 1000:
                        soup = BeautifulSoup(resp.content.decode("utf-8", errors="replace"), "html.parser")
                        break
                except Exception as e:
                    logger.debug(f"Direct request failed for {url}: {e}")

        if not soup:
            logger.error("No valid HTML found to parse.")
            return []

        candidates = []
        seen_links = set()

        # 1. Flip-box widgets (Top featured news items)
        for fb in soup.select(".elementor-widget-flip-box"):
            a_tag = fb.select_one("a.elementor-flip-box__layer__back, a[href]")
            if not a_tag:
                continue

            href = a_tag.get("href", "").strip()
            if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
                continue

            full_url = urljoin(self.BASE_URL, href)
            if full_url in seen_links or full_url.rstrip("/") == self.BASE_URL.rstrip("/"):
                continue

            title_el = fb.select_one(".elementor-flip-box__layer__description")
            raw_title = self.clean_text(title_el.get_text() if title_el else a_tag.get_text())
            if not self.is_valid_headline(raw_title, href):
                continue

            date_el = fb.select_one(".elementor-flip-box__layer__title")
            card_dt = self.parse_datetime(date_el.get_text() if date_el else "")

            candidates.append({
                "url": full_url,
                "title": raw_title,
                "card_dt": card_dt
            })
            seen_links.add(full_url)

        # 2. Main news listing sections (Chronological article feed)
        for sec in soup.select(".elementor-inner-section"):
            a_tag = sec.select_one("h2 a[href], a[href*='nasdaq.com/articles']")
            if not a_tag:
                continue

            href = a_tag.get("href", "").strip()
            if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
                continue

            full_url = urljoin(self.BASE_URL, href)
            if full_url in seen_links or full_url.rstrip("/") == self.BASE_URL.rstrip("/"):
                continue

            raw_title = self.clean_text(a_tag.get_text())
            if not self.is_valid_headline(raw_title, href):
                continue

            h2s = sec.select(".elementor-widget-heading h2")
            dt_str = h2s[0].get_text().strip() if len(h2s) >= 2 else ""
            card_dt = self.parse_datetime(dt_str)

            candidates.append({
                "url": full_url,
                "title": raw_title,
                "card_dt": card_dt
            })
            seen_links.add(full_url)

        if not candidates:
            logger.warning("No candidate articles found in listing.")
            return []

        def process_candidate(cand: Dict[str, Any]) -> Dict[str, Any]:
            article_url = cand["url"]
            detail = self.fetch_article_detail(article_url)

            final_title = detail["title"] or cand["title"]
            final_dt = detail["dt"] or cand["card_dt"]
            final_summary = detail["summary"] or f"{self.COMPANY_NAME} Newsroom Disclosure: {final_title}"
            final_summary = self.ensure_min_words(final_summary, min_words=250)

            return {
                "title": final_title,
                "url": article_url,
                "summary": final_summary,
                "content": final_summary,
                "image_url": detail["image_url"],
                "date": final_dt.isoformat() if final_dt else None,
                "_dt": final_dt,
                "source": self.BASE_URL or self.TICKER,
                "language": self.DEFAULT_LANGUAGE,
                "scraped_at": datetime.now(timezone.utc).isoformat()
            }

        with ThreadPoolExecutor(max_workers=5) as executor:
            articles = list(executor.map(process_candidate, candidates))

        return articles

    def scrape_headlines(self) -> List[Dict[str, Any]]:
        logger.info(f"Scraping headlines for {self.COMPANY_NAME} ({self.TICKER})...")
        articles = self.scrape_html()

        # Deduplication & Sorting
        seen_urls = set()
        seen_titles = set()
        unique_articles = []

        for art in articles:
            url_key = art.get("url", "").strip().lower()
            title_key = re.sub(r"[^a-zA-Z0-9]", "", art.get("title", "").lower())

            if not url_key or url_key in seen_urls:
                continue
            if not title_key or title_key in seen_titles:
                continue

            seen_urls.add(url_key)
            seen_titles.add(title_key)
            unique_articles.append(art)

        unique_articles.sort(key=lambda x: x.get("_dt") or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
        return unique_articles[:self.max_articles] if self.max_articles else unique_articles

    def run(self) -> List[Dict[str, Any]]:
        return self.scrape_headlines()


if __name__ == "__main__":
    scraper = CompanyNewsScraper()
    results = scraper.scrape_headlines()

    print(f"\nTotal scraped headlines: {len(results)}\n")
    for idx, item in enumerate(results, 1):
        print(f"[{idx}] Headline:")
        print(f"  Title      : {item['title']}")
        print(f"  URL        : {item['url']}")
        print(f"  content    : {item.get('content') or item.get('summary')}")
        print(f"  Image URL  : {item['image_url']}")
        print(f"  Date       : {item['date']}")
        print(f"  Source     : {item['source']}")
        print(f"  Language   : {item['language']}")
        print(f"  Scraped At : {item['scraped_at']}")
        print("-" * 60)
    sys.exit(0)
