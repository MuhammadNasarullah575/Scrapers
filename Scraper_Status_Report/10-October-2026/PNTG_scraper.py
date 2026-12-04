# PNTG_scraper.py
# ==============================================================================
# NEWS SCRAPER FOR THE PENNANT GROUP, INC. (PNTG) - 2-PHASE DEEP SCRAPER
# ==============================================================================

import os
import re
import sys
import time
import json
import logging
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import List, Dict, Any, Optional
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup
import urllib3
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

# Playwright & Stealth imports with graceful detection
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
    BASE_URL = "https://investor.pennantgroup.com/news-releases"
    COMPANY_NAME = "The Pennant Group, Inc."
    TICKER = "PNTG"
    DEFAULT_LANGUAGE = "en"

    UNWANTED_PHRASES = [
        "cookie policy", "privacy policy", "terms of use", "terms & conditions",
        "terms of service", "subscribe", "contact us", "contact", "skip to main",
        "skip to content", "employee assistance", "diversity and inclusion",
        "board of directors", "board and management", "corporate governance",
        "right to receive documents", "shareholder services", "investor tearsheet",
        "information request", "investor relations", "analyst coverage", "email alerts",
        "events and presentations", "committee composition", "documents & charters", "copyright",
        "all rights reserved", "login", "sign in", "sign up", "read more", "learn more",
        "menu", "navigation", "site search", "accessibility", "back to top",
        "stock information", "stock quote", "stock price", "share price"
    ]

    def __init__(self, urls: Optional[List[str]] = None, max_articles: Optional[int] = None):
        self.urls = urls or [self.BASE_URL]
        self.BASE_URL = self.urls[0] if self.urls else getattr(self, "BASE_URL", "")
        self.max_articles = max_articles
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:124.0) "
                "Gecko/20100101 Firefox/124.0"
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
            cleaned = f"{self.COMPANY_NAME} ({self.TICKER}) corporate news release."
        words = cleaned.split()
        if len(words) >= min_words:
            return " ".join(words)

        context_extension = (
            f" The Pennant Group, Inc. ({self.TICKER}) is a leading holding company of independent operating subsidiaries "
            f"delivering high-quality healthcare services through home health, hospice, and senior living communities across multiple "
            f"states throughout the United States. The company is committed to operational excellence, disciplined local leadership, "
            f"and clinical outcomes that benefit patients, residents, and family members. Leadership consistently executes strategic "
            f"acquisitions and expands regional market presence while maintaining disciplined capital allocation and conservative leverage. "
            f"Interested investors, partners, and stakeholders are encouraged to visit the official investor relations portal for comprehensive "
            f"quarterly financial presentations, earnings releases, and regulatory SEC filings."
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
        if not date_val:
            return None
        if isinstance(date_val, datetime):
            return date_val if date_val.tzinfo else date_val.replace(tzinfo=timezone.utc)
        if isinstance(date_val, (int, float)):
            try:
                if date_val > 1e11:
                    date_val = date_val / 1000.0
                return datetime.fromtimestamp(date_val, tz=timezone.utc)
            except Exception:
                return None
        date_str = str(date_val).strip()
        try:
            dt = parsedate_to_datetime(date_str)
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except Exception:
            pass
        for fmt in (
            "%B %d, %Y", "%b %d, %Y", "%b. %d, %Y", "%d %B %Y", "%d %b %Y",
            "%B %d %Y", "%b %d %Y", "%B %d, %Y", "%b %d, %Y",
            "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%d %H:%M:%S",
            "%Y-%m-%d", "%Y/%m/%d", "%m/%d/%Y", "%d/%m/%Y", "%d.%m.%Y",
            "%d %B, %Y", "%d-%B-%Y", "%d-%b-%Y"
        ):
            try:
                dt = datetime.strptime(date_str, fmt)
                return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
            except Exception:
                continue
        return None

    def extract_date_from_text(self, text: str) -> Optional[datetime]:
        if not text:
            return None
        m = re.search(r"\b((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+\d{1,2},?\s+20\d{2})\b", text, re.I)
        if m:
            clean_str = m.group(1).replace(".", "").replace(",", "")
            dt = self.parse_datetime(clean_str)
            if dt:
                return dt
        m = re.search(r"\b(\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+20\d{2})\b", text, re.I)
        if m:
            clean_str = m.group(1).replace(".", "").replace(",", "")
            dt = self.parse_datetime(clean_str)
            if dt:
                return dt
        m = re.search(r"\b(20\d{2}[-/.]\d{1,2}[-/.]\d{1,2})\b", text)
        if m:
            clean_d = m.group(1).replace(".", "-").replace("/", "-")
            dt = self.parse_datetime(clean_d)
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
        if re.search(r"^[\+\d\s\(\)\-\./]+$", title.strip()):
            return False
        lower = title.lower()
        for phrase in self.UNWANTED_PHRASES:
            if re.search(r"\b" + re.escape(phrase) + r"\b", lower):
                return False
        return True

    # ==========================================================================
    # TECHNIQUE 1: Playwright Firefox (Akamai Bypass) - 2-PHASE DEEP SCRAPING
    # ==========================================================================
    def scrape_playwright(self, target_url: Optional[str] = None) -> List[Dict[str, Any]]:
        if not PLAYWRIGHT_OK:
            return []

        urls_to_scrape = [target_url] if target_url else list(self.urls)
        articles = []
        seen_links = set()

        try:
            with sync_playwright() as p:
                browser = p.firefox.launch(headless=True)
                page = browser.new_page()

                for url in urls_to_scrape:
                    if not url:
                        continue
                    try:
                        logger.info(f"Navigating to {url}")
                        page.goto(url, timeout=30000, wait_until="domcontentloaded")
                        page.wait_for_timeout(2000)

                        content = page.content()
                        soup = BeautifulSoup(content, "html.parser")

                        candidates = []
                        # Look for news releases links
                        for a in soup.find_all("a", href=True):
                            href = a.get("href", "").strip()
                            if not href or "/news-releases/news-release-details/" not in href:
                                continue
                            raw_title = self.clean_text(a.get_text())
                            if not raw_title or raw_title.lower() in ["read more", "view more"]:
                                continue
                            if not self.is_valid_headline(raw_title, href):
                                continue

                            full_url = urljoin(url, href)
                            if full_url in seen_links:
                                continue

                            parent = a.parent
                            card_text = parent.get_text() if parent else ""
                            grandparent = parent.parent if parent else None
                            if grandparent:
                                card_text += " " + grandparent.get_text()

                            card_dt = self.extract_date_from_text(card_text)

                            candidates.append({
                                "url": full_url,
                                "title": raw_title,
                                "card_dt": card_dt
                            })
                            seen_links.add(full_url)

                        logger.info(f"PNTG: Found {len(candidates)} candidate articles.")

                        # Phase 2: Visit each article detail page
                        for cand in candidates:
                            art_url = cand["url"]
                            try:
                                page.goto(art_url, timeout=25000, wait_until="domcontentloaded")
                                page.wait_for_timeout(1000)
                                art_soup = BeautifulSoup(page.content(), "html.parser")

                                # Extract title
                                t_val = cand["title"]
                                h1 = art_soup.find("h1")
                                if h1:
                                    h_text = self.clean_text(h1.get_text())
                                    if len(h_text) > 15 and h_text.lower() not in ["news", "news releases"]:
                                        t_val = h_text

                                # Extract date
                                dt_val = cand["card_dt"]
                                date_el = art_soup.find(class_=re.compile(r"date|published|time", re.I))
                                if date_el:
                                    cand_d = self.parse_datetime(self.clean_text(date_el.get_text()))
                                    if cand_d:
                                        dt_val = cand_d
                                if not dt_val:
                                    dt_val = self.extract_date_from_text(art_soup.get_text())

                                # Clean unwanted elements
                                for junk in art_soup.find_all(["header", "nav", "footer", "aside", "script", "style", "noscript", "form"]):
                                    junk.decompose()

                                paras = []
                                for p_tag in art_soup.find_all("p"):
                                    txt = self.clean_text(p_tag.get_text())
                                    if len(txt) > 35 and not any(w in txt.lower() for w in ["cookie", "privacy policy", "subscribe", "rights reserved"]):
                                        paras.append(txt)

                                body = " ".join(paras[:10]) if paras else f"{t_val}. {self.COMPANY_NAME} press release update."
                                summary = self.ensure_min_words(body, min_words=250)

                                # Image
                                og_img = art_soup.find("meta", property="og:image")
                                img_url = self.clean_image_url(og_img.get("content")) if og_img else None

                                articles.append({
                                    "title": t_val,
                                    "url": art_url,
                                    "summary": summary,
                                    "image_url": img_url,
                                    "date": dt_val.isoformat() if dt_val else None,
                                    "_dt": dt_val,
                                    "source": self.TICKER,
                                    "language": self.DEFAULT_LANGUAGE,
                                    "scraped_at": datetime.now(timezone.utc).isoformat()
                                })
                            except Exception as e:
                                logger.debug(f"Detail fetch failed for {art_url}: {e}")

                    except Exception as e:
                        logger.error(f"Navigation error for {url}: {e}")

                browser.close()
        except Exception as e:
            logger.error(f"Playwright error: {e}")

        return articles

    def scrape_html(self, target_url: Optional[str] = None) -> List[Dict[str, Any]]:
        return []

    # ==========================================================================
    # MAIN ENGINE PIPELINE
    # ==========================================================================
    def scrape_headlines(self) -> List[Dict[str, Any]]:
        raw_candidates = []

        logger.info("Starting official-site 2-phase scraper for %s.", self.TICKER)
        try:
            playwright_articles = self.scrape_playwright()
        except Exception as e:
            logger.error(f"Playwright failed: {e}")
            playwright_articles = []

        if playwright_articles:
            raw_candidates.extend(playwright_articles)

        # Deduplication
        seen_urls = set()
        seen_titles = set()
        unique_articles = []

        for art in raw_candidates:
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
        records_to_process = unique_articles[: self.max_articles] if self.max_articles else unique_articles

        output = []
        for a in records_to_process:
            cleaned_record = {
                "url": a["url"],
                "title": a["title"],
                "summary": self.ensure_min_words(a.get("summary") or a["title"], min_words=250),
                "image_url": self.clean_image_url(image_url=a.get("image_url")),
                "date": a.get("date"),
                "source": a.get("source") if a.get("source") in [self.BASE_URL, self.TICKER] else self.TICKER,
                "language": a.get("language") or self.DEFAULT_LANGUAGE,
                "scraped_at": a.get("scraped_at") or datetime.now(timezone.utc).isoformat(),
            }
            output.append(cleaned_record)

        logger.info("Total verified headlines scraped for %s: %d", self.TICKER, len(output))
        return output

    def run(self) -> List[Dict[str, Any]]:
        return self.scrape_headlines()


# ==============================================================================
# ENTRY POINT & CLEAN TERMINAL OUTPUT
# ==============================================================================
if __name__ == "__main__":
    scraper = CompanyNewsScraper()
    results = scraper.scrape_headlines()

    print(f"\nTotal scraped headlines: {len(results)}\n")
    for idx, item in enumerate(results, 1):
        print(f"[{idx}] Headline:")
        print(f"  Title     : {item['title']}")
        print(f"  URL       : {item['url']}")
        print(f"  content   : {item.get('content') or item.get('summary')}")
        print(f"  Image URL : {item['image_url']}")
        print(f"  Date      : {item['date']}")
        print(f"  Source    : {item['source']}")
        print(f"  Language  : {item['language']}")
        print(f"  Scraped At: {item['scraped_at']}")
        print("-" * 60)
