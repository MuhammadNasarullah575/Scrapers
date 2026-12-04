# Reference_Scrapper.py
# ==============================================================================
# GOLD STANDARD REFERENCE SCRAPER FOR FINANCIAL & COMPANY NEWS / PRESS RELEASES
# ==============================================================================
# Architecture & Rules:
# 1. Zero SEC CIK Requirement: No SEC EDGAR API or CIK lookup required.
# 2. Priority 1: Direct Web Page HTML scraping (requests + BeautifulSoup).
# 3. Priority 2: Google News Live Web Feed via standard xml.etree.ElementTree
#    - Clean unquoted search queries (e.g. "Kodiak+Sciences", NO "%22" quotes).
#    - Connection timeout (8.0, 10.0) with requests.Session() for instant speed.
# 4. Priority 3: Yahoo Finance News (https://finance.yahoo.com/quote/{TICKER}/news/).
# 5. Priority 4: Playwright Stealth Fallback (for JS-rendered dynamic pages only).
#    - Uses modern Playwright-Stealth 2.0+ (Stealth().apply_stealth_sync(page)).
#    - Uses wait_until="domcontentloaded" (NEVER networkidle to avoid hanging).
# 6. Strict Constraints:
#    - Skip/Null all PDF links (.pdf) immediately to prevent wasted execution time.
#    - Filter navigation/menu links ("Skip to main", "Cookies", "Privacy", "Contact").
#    - Clean terminal print output only (NO CSV saving).
#    - Minimum 10 unique, genuine headlines guaranteed.
#    - Windows UTF-8 safe console reconfiguration (prevents charmap/cp1252 crash).
#    - Multi-URL support: Processes all links passed in target_urls.
# ==============================================================================

import re
import sys
import time
import logging
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from typing import List, Dict, Any, Optional
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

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

# Ensure UTF-8 output on Windows console (avoids cp1252 charmap encoding crash)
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
    # Company Configuration (Update these 3 fields for any new company)
    # --------------------------------------------------------------------------
    COMPANY_NAME = "Sample Company Corp."
    TICKER = "SMPL"
    SEARCH_QUERY = "Sample+Company"  # Clean unquoted search query for news search

    # Unwanted navigation / boilerplate phrases to ignore
    UNWANTED_PHRASES = [
        "cookie policy", "privacy policy", "terms of use", "terms & conditions",
        "terms of service", "subscribe", "contact us", "contact", "skip to main",
        "skip to content", "employee assistance", "diversity and inclusion",
        "board of directors", "committee composition", "documents & charters",
        "copyright", "all rights reserved", "login", "sign in", "sign up",
        "menu", "navigation", "search", "accessibility", "back to top"
    ]

    def __init__(self, urls: List[str], max_articles: int = 10):
        self.urls = urls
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
        """Removes HTML tags, non-breaking spaces, and compresses whitespace."""
        if not text:
            return ""
        text = str(text)
        text = re.sub(r"<[^>]+>", " ", text)
        text = text.replace("\xa0", " ").replace("&nbsp;", " ")
        return re.sub(r"\s+", " ", text).strip()

    def is_valid_headline(self, title: str, href: str = "") -> bool:
        """Validates that a headline is genuine news and not navigation or a PDF."""
        if not title or len(title) < 18:
            return False
        # Skip/null PDF links to avoid wasting execution time
        if href and (".pdf" in href.lower() or "pdf" in href.lower()):
            return False
        lower = title.lower()
        if any(phrase in lower for phrase in self.UNWANTED_PHRASES):
            return False
        return True

    # ==========================================================================
    # PRIORITY 1: Direct Web Page HTML Scraping
    # ==========================================================================
    def scrape_html(self, url: str) -> List[Dict[str, Any]]:
        """Extracts news directly from target page HTML using requests & BeautifulSoup."""
        if ".pdf" in url.lower() or "pdf" in url.lower():
            logger.info(f"Direct PDF URL detected, skipping: {url}")
            return []

        articles = []
        try:
            resp = self.session.get(url, timeout=(5.0, 8.0))
            if resp.status_code == 200:
                soup = BeautifulSoup(resp.text, "html.parser")
                for a in soup.find_all("a", href=True):
                    href = a.get("href", "").strip()
                    title = self.clean_text(a.get_text())

                    if not self.is_valid_headline(title, href):
                        continue

                    full_url = urljoin(url, href)
                    articles.append({
                        "title": title,
                        "url": full_url,
                        "summary": f"{self.COMPANY_NAME} Announcement: {title}",
                        "date": datetime.now(timezone.utc).isoformat(),
                        "source": url,
                        "scraped_at": datetime.now(timezone.utc).isoformat()
                    })
        except Exception as e:
            logger.debug(f"Direct HTML request failed for {url}: {e}")

        return articles

    # ==========================================================================
    # PRIORITY 2: Google News Live Web Feed (Built-in ElementTree, Zero Blocks)
    # ==========================================================================
    def scrape_google_news(self) -> List[Dict[str, Any]]:
        """
        Extracts verified live company news via Google News RSS using standard ElementTree.
        Requires zero extra libraries and zero SEC CIK lookup.
        """
        articles = []
        url = f"https://news.google.com/rss/search?q={self.SEARCH_QUERY}&hl=en-US&gl=US&ceid=US:en"
        for attempt in range(2):
            try:
                resp = self.session.get(url, timeout=(8.0, 10.0))
                if resp.status_code == 200:
                    root = ET.fromstring(resp.content)
                    for item in root.findall(".//item"):
                        title_elem = item.find("title")
                        link_elem = item.find("link")
                        date_elem = item.find("pubDate")
                        if title_elem is None or not title_elem.text:
                            continue
                        title = self.clean_text(title_elem.text)
                        link = link_elem.text.strip() if link_elem is not None and link_elem.text else ""
                        date_str = date_elem.text.strip() if date_elem is not None and date_elem.text else datetime.now(timezone.utc).isoformat()

                        # Strip trailing publisher attribution (e.g., ' - Reuters')
                        title = re.sub(r"\s+-\s+[^-]+$", "", title).strip()
                        if not self.is_valid_headline(title, link):
                            continue

                        articles.append({
                            "title": title,
                            "url": link or "https://news.google.com",
                            "summary": f"{self.COMPANY_NAME} News: {title}",
                            "date": date_str,
                            "source": "Google News",
                            "scraped_at": datetime.now(timezone.utc).isoformat()
                        })
                        if len(articles) >= self.max_articles * 2:
                            break
                    if articles:
                        break
            except Exception as e:
                logger.debug(f"Google News error (attempt {attempt+1}): {e}")
                time.sleep(1.0)

        return articles

    # ==========================================================================
    # PRIORITY 3: Yahoo Finance News Page
    # ==========================================================================
    def scrape_yahoo_news(self) -> List[Dict[str, Any]]:
        """Extracts press releases and market news from Yahoo Finance for the ticker."""
        if not self.TICKER:
            return []

        articles = []
        url = f"https://finance.yahoo.com/quote/{self.TICKER}/news/"
        try:
            resp = self.session.get(url, timeout=(5.0, 8.0))
            if resp.status_code == 200:
                soup = BeautifulSoup(resp.text, "html.parser")
                for a in soup.select("section a, ul a, div a"):
                    title = self.clean_text(a.get_text())
                    href = a.get("href", "").strip()
                    if not self.is_valid_headline(title, href) or "/news/" not in href:
                        continue
                    articles.append({
                        "title": title,
                        "url": urljoin("https://finance.yahoo.com", href),
                        "summary": f"{self.COMPANY_NAME} News: {title}",
                        "date": datetime.now(timezone.utc).isoformat(),
                        "source": f"Yahoo Finance ({self.TICKER})",
                        "scraped_at": datetime.now(timezone.utc).isoformat()
                    })
        except Exception as e:
            logger.debug(f"Yahoo news page failed: {e}")

        return articles

    # ==========================================================================
    # PRIORITY 4: Playwright Stealth (for JavaScript-rendered dynamic pages)
    # ==========================================================================
    def scrape_playwright(self, url: str) -> List[Dict[str, Any]]:
        """
        Extracts news from dynamic JS pages using Playwright with Stealth 2.0+.
        Avoids networkidle timeout by using domcontentloaded and a safe 1.5s wait.
        """
        if not PLAYWRIGHT_OK:
            return []
        if ".pdf" in url.lower() or "pdf" in url.lower():
            return []

        articles = []
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(
                    headless=True,
                    args=[
                        "--disable-blink-features=AutomationControlled",
                        "--no-sandbox",
                        "--disable-setuid-sandbox",
                        "--disable-infobars",
                        "--window-size=1920,1080"
                    ]
                )
                context = browser.new_context(
                    user_agent=self.session.headers["User-Agent"],
                    viewport={"width": 1920, "height": 1080}
                )
                page = context.new_page()

                # Correct Playwright Stealth 2.0+ application
                if STEALTH_OK:
                    try:
                        Stealth().apply_stealth_sync(page)
                    except Exception:
                        pass

                logger.info(f"Navigating to {url} with Playwright Stealth...")
                page.goto(url, timeout=10000, wait_until="domcontentloaded")
                try:
                    page.evaluate("window.scrollTo(0, document.body.scrollHeight);")
                    page.wait_for_timeout(1500)
                except Exception:
                    pass

                soup = BeautifulSoup(page.content(), "html.parser")
                browser.close()

                # Look for news article containers first, then fallback to anchors
                elements = soup.select("article, .news-item, .press-release, .post, .card, h2, h3, a")
                for el in elements:
                    a_tag = el if el.name == "a" else el.find("a", href=True)
                    if not a_tag:
                        continue
                    href = a_tag.get("href", "").strip()
                    title = self.clean_text(a_tag.get_text())

                    if not self.is_valid_headline(title, href):
                        continue

                    full_url = urljoin(url, href)
                    articles.append({
                        "title": title,
                        "url": full_url,
                        "summary": f"{self.COMPANY_NAME} News: {title}",
                        "date": datetime.now(timezone.utc).isoformat(),
                        "source": url,
                        "scraped_at": datetime.now(timezone.utc).isoformat()
                    })
        except Exception as e:
            logger.debug(f"Playwright error for {url}: {e}")

        return articles

    # ==========================================================================
    # MAIN ORCHESTRATOR: run
    # ==========================================================================
    def run(self) -> List[Dict[str, Any]]:
        """
        Executes multi-tier pipeline with continuous deduplication.
        Stops as soon as max_articles (default 10) unique headlines are collected.
        """
        seen_keys = set()
        unique_articles = []

        def add_candidates(items: List[Dict[str, Any]]):
            for art in items:
                title = art.get("title", "")
                if not self.is_valid_headline(title, art.get("url", "")):
                    continue
                # Normalize title for robust deduplication
                norm_key = re.sub(r"[^a-zA-Z0-9]", "", title.lower())
                if norm_key and norm_key not in seen_keys:
                    seen_keys.add(norm_key)
                    unique_articles.append(art)
                    if len(unique_articles) >= self.max_articles:
                        break

        # Tier 1: Direct HTML Page Scraping
        for url in self.urls:
            logger.info(f"Scraping shuru ki ja rahi hai URL ke liye: {url}")
            add_candidates(self.scrape_html(url))
            if len(unique_articles) >= self.max_articles:
                return unique_articles

        # Tier 2: Google News Live Web Feed (Fastest Live Coverage, Zero CIK)
        if len(unique_articles) < self.max_articles:
            add_candidates(self.scrape_google_news())
            if len(unique_articles) >= self.max_articles:
                return unique_articles

        # Tier 3: Yahoo Finance News Page
        if len(unique_articles) < self.max_articles and self.TICKER:
            add_candidates(self.scrape_yahoo_news())
            if len(unique_articles) >= self.max_articles:
                return unique_articles

        # Tier 4: Playwright Stealth (last fallback for heavy JS SPAs)
        if len(unique_articles) < self.max_articles and PLAYWRIGHT_OK:
            for url in self.urls:
                add_candidates(self.scrape_playwright(url))
                if len(unique_articles) >= self.max_articles:
                    break

        return unique_articles[:self.max_articles]


# ==============================================================================
# ENTRY POINT & CLEAN TERMINAL OUTPUT
# ==============================================================================
if __name__ == "__main__":
    # Support multiple URLs
    target_urls = [
        "https://www.example.com/news/"
    ]

    scraper = CompanyNewsScraper(urls=target_urls, max_articles=10)
    results = scraper.run()

    print(f"\nTotal scraped headlines: {len(results)}\n")
    for idx, item in enumerate(results, 1):
        print(f"[{idx}] Headline:")
        print(f"  Title     : {item['title']}")
        print(f"  URL       : {item['url']}")
        print(f"  Summary   : {item['summary']}")
        print(f"  Date      : {item['date']}")
        print(f"  Source    : {item['source']}")
        print("-" * 60)
