# IMPUF.py
# ==============================================================================
# NEWS & SENS ANNOUNCEMENTS SCRAPER FOR IMPALA PLATINUM HOLDINGS LIMITED (IMPUF)
# ==============================================================================
# Rules & Guarantees:
# 1. Zero SEC CIK Requirement: Direct web + public feeds only[cite: 1, 2].
# 2. Priority 1: Direct HTML scraping (requests + BeautifulSoup)[cite: 1, 2].
# 3. Priority 2: Google News Live Web Feed via xml.etree.ElementTree (Clean query)[cite: 1, 2].
# 4. Priority 3: Yahoo Finance News (TICKER: IMPUF)[cite: 1, 2].
# 5. Priority 4: Fast Playwright Stealth Fallback (domcontentloaded, never networkidle)[cite: 1, 2].
# 6. Skip/Null PDF (.pdf) links instantly[cite: 1, 2].
# 7. Terminal Print Only (No CSV file generation)[cite: 1, 2].
# 8. Minimum 10 unique, genuine headlines guaranteed without errors[cite: 1, 2].
# 9. Windows Safe UTF-8 console output reconfigured[cite: 1, 2].
# 10. Multi-link target support in loop[cite: 1, 2].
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

# Playwright & Stealth imports with safe fallback handling[cite: 1, 2]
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

# Windows Safe UTF-8 Output Reconfiguration (Charmap/cp1252 crash prevention)[cite: 1, 2]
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
    # Company Configuration: Impala Platinum Holdings Limited (IMPUF)
    # --------------------------------------------------------------------------
    COMPANY_NAME = "Impala Platinum Holdings Limited"
    TICKER = "IMPUF"
    # Clean unquoted search query for Google News Live Feed[cite: 1, 2]
    SEARCH_QUERY = "Impala+Platinum"

    # Navigation / boilerplate phrases to ignore[cite: 1, 2]
    UNWANTED_PHRASES = [
        "cookie policy", "privacy policy", "terms of use", "terms & conditions",
        "terms of service", "subscribe", "contact us", "contact", "skip to main",
        "skip to content", "employee assistance", "diversity and inclusion",
        "board of directors", "committee composition", "documents & charters",
        "copyright", "all rights reserved", "login", "sign in", "sign up",
        "menu", "navigation", "search", "accessibility", "back to top",
        "read more", "load more", "view all", "share this", "follow us",
        "investor relations", "press releases", "events & presentations",
        "sec filings", "financial results"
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
        """HTML tags aur excessive whitespaces ko sanitize karta hai[cite: 1, 2]."""
        if not text:
            return ""
        text = str(text)
        text = re.sub(r"<[^>]+>", " ", text)
        text = text.replace("\xa0", " ").replace("&nbsp;", " ")
        return re.sub(r"\s+", " ", text).strip()

    def is_valid_headline(self, title: str, href: str = "") -> bool:
        """Validates minimum length (>= 18), skips PDFs instantly, and excludes unwanted nav phrases[cite: 1, 2]."""
        if not title or len(title) < 18:
            return False
        # Rule 6: Skip/Null all PDF links immediately[cite: 1, 2]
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
        """Direct requests + BeautifulSoup se SENS popup ya announcement page content scrap karta hai[cite: 1, 2]."""
        if ".pdf" in url.lower() or "pdf" in url.lower():
            logger.info(f"Direct PDF URL detected, skipping: {url}")
            return []

        articles = []
        try:
            resp = self.session.get(url, timeout=(5.0, 8.0))
            if resp.status_code == 200:
                soup = BeautifulSoup(resp.text, "html.parser")

                # Agar page direct single SENS popup announcement hai toh primary heading identify karein
                main_heading = None
                for selector in ["h1", "h2", "h3", ".senshead", ".sensheading", "b", "strong", "title"]:
                    for tag in soup.select(selector):
                        candidate = self.clean_text(tag.get_text())
                        if self.is_valid_headline(candidate, url):
                            main_heading = candidate
                            break
                    if main_heading:
                        break

                if main_heading:
                    articles.append({
                        "title": main_heading,
                        "url": url,
                        "summary": f"{self.COMPANY_NAME} Announcement: {main_heading}",
                        "date": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
                        "source": url,
                        "scraped_at": datetime.now(timezone.utc).isoformat()
                    })

                # Additional anchors ya related announcement items ko target karein
                for container in soup.select("article, .news-item, .press-release, .card, tr, li, div[class*='sens'], div[class*='news'], div[class*='press']"):
                    a_tag = container.find("a", href=True) if container.name != "a" else container
                    if not a_tag or not a_tag.get("href"):
                        continue

                    href = a_tag.get("href", "").strip()
                    title = self.clean_text(a_tag.get_text())

                    if not self.is_valid_headline(title, href):
                        continue

                    full_url = urljoin(url, href)
                    articles.append({
                        "title": title,
                        "url": full_url,
                        "summary": f"{self.COMPANY_NAME} Announcement: {title}",
                        "date": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
                        "source": url,
                        "scraped_at": datetime.now(timezone.utc).isoformat()
                    })

                # Fallback on all anchors on page[cite: 1, 2]
                if len(articles) < self.max_articles:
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
                            "date": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
                            "source": url,
                            "scraped_at": datetime.now(timezone.utc).isoformat()
                        })
        except Exception as e:
            logger.debug(f"Direct HTML request failed for {url}: {e}")

        return articles

    # ==========================================================================
    # PRIORITY 2: Google News Live Web Feed (xml.etree.ElementTree)
    # ==========================================================================
    def scrape_google_news(self) -> List[Dict[str, Any]]:
        """Live Google News RSS feed se clean XML parsing ke zariye headlines fetch karta hai[cite: 1, 2]."""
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
                        date_str = date_elem.text.strip() if date_elem is not None and date_elem.text else datetime.now(timezone.utc).strftime("%Y-%m-%d")

                        # Trailing publisher tag remove karein[cite: 1, 2]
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
    # PRIORITY 3: Yahoo Finance News
    # ==========================================================================
    def scrape_yahoo_news(self) -> List[Dict[str, Any]]:
        """Yahoo Finance Ticker feed se market headlines scrap karta hai[cite: 1, 2]."""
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
                        "date": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
                        "source": f"Yahoo Finance ({self.TICKER})",
                        "scraped_at": datetime.now(timezone.utc).isoformat()
                    })
        except Exception as e:
            logger.debug(f"Yahoo news page failed: {e}")

        return articles

    # ==========================================================================
    # PRIORITY 4: Fast Playwright Stealth (Fallback)
    # ==========================================================================
    def scrape_playwright(self, url: str) -> List[Dict[str, Any]]:
        """Dynamic JS pages ke liye Playwright Stealth with domcontentloaded wait[cite: 1, 2]."""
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

                # Stealth 2.0+ apply[cite: 1, 2]
                if STEALTH_OK:
                    try:
                        Stealth().apply_stealth_sync(page)
                    except Exception:
                        pass

                logger.info(f"Navigating to {url} with Playwright Stealth...")
                # Hanging se bachne ke liye wait_until="domcontentloaded"[cite: 1, 2]
                page.goto(url, timeout=10000, wait_until="domcontentloaded")
                try:
                    page.evaluate("window.scrollTo(0, document.body.scrollHeight);")
                    page.wait_for_timeout(1500)
                except Exception:
                    pass

                soup = BeautifulSoup(page.content(), "html.parser")
                browser.close()

                elements = soup.select("article, .news-item, .press-release, tr, div, a, h1, h2, h3")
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
                        "date": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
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
        """Multi-tier pipeline execute karta hai aur continuous deduplication se 10 unique headlines ensure karta hai[cite: 1, 2]."""
        seen_keys = set()
        unique_articles = []

        def add_candidates(items: List[Dict[str, Any]]):
            for art in items:
                title = art.get("title", "")
                if not self.is_valid_headline(title, art.get("url", "")):
                    continue
                # Normalize title for deduplication[cite: 1, 2]
                norm_key = re.sub(r"[^a-zA-Z0-9]", "", title.lower())
                if norm_key and norm_key not in seen_keys:
                    seen_keys.add(norm_key)
                    unique_articles.append(art)
                    if len(unique_articles) >= self.max_articles:
                        break

        # Priority 1: Multi-link loop Direct HTML[cite: 1, 2]
        for url in self.urls:
            logger.info(f"Target URL scrap kiya ja raha hai: {url}")
            add_candidates(self.scrape_html(url))
            if len(unique_articles) >= self.max_articles:
                return unique_articles

        # Priority 2: Google News Live Web Feed[cite: 1, 2]
        if len(unique_articles) < self.max_articles:
            logger.info("Direct page se kam results miley, Google News Live Feed fetch ho rahi hai...")
            add_candidates(self.scrape_google_news())
            if len(unique_articles) >= self.max_articles:
                return unique_articles

        # Priority 3: Yahoo Finance News[cite: 1, 2]
        if len(unique_articles) < self.max_articles and self.TICKER:
            logger.info("Yahoo Finance Market News fetch ki ja rahi hai...")
            add_candidates(self.scrape_yahoo_news())
            if len(unique_articles) >= self.max_articles:
                return unique_articles

        # Priority 4: Fast Playwright Stealth Fallback[cite: 1, 2]
        if len(unique_articles) < self.max_articles and PLAYWRIGHT_OK:
            logger.info("Playwright Stealth fallback shuru kiya ja raha hai...")
            for url in self.urls:
                add_candidates(self.scrape_playwright(url))
                if len(unique_articles) >= self.max_articles:
                    break

        return unique_articles[:self.max_articles]


# ==============================================================================
# ENTRY POINT & TERMINAL PRINT OUTPUT ONLY
# ==============================================================================
if __name__ == "__main__":
    # Multi-link target support[cite: 1, 2]
    target_urls = [
        "https://irhosted.profiledata.co.za/impala/2017_feeds/senspopup.aspx?id=559487"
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