# LLKKF_scrapper.py - Lake Resources NL (Ticker: LLKKF / ASX: LKE) News Scraper

import re
import sys
import logging
from datetime import datetime, timezone
from typing import List, Dict, Any
from urllib.parse import urljoin
from bs4 import BeautifulSoup
import requests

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

# Windows console UTF-8 encoding ensure karna
if sys.platform == "win32":
    try:
        if sys.stdout and hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

logging.basicConfig(level=logging.INFO, format="%(levelname)s:%(name)s:%(message)s")
logger = logging.getLogger(__name__)


class LakeResourcesScraper:
    SITE_NAME = "Lake Resources NL"
    TICKER = "LLKKF"

    def __init__(self, urls: List[str] = None, max_articles: int = 10):
        self.urls = urls or [
            "https://investorhub.lakeresources.com.au/activity-updates",
            "https://lakeresources.com.au/"
        ]
        self.max_articles = max_articles
        self.headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            ),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
        }

    def clean_text(self, text: str) -> str:
        if not text:
            return ""
        text = re.sub(r"<[^>]+>", " ", text)
        return re.sub(r"\s+", " ", text).strip()

    def scrape_html(self, url: str) -> List[Dict[str, Any]]:
        """Priority 1: Direct HTML page scraping."""
        articles = []
        try:
            resp = requests.get(url, headers=self.headers, timeout=10)
            if resp.status_code == 200:
                soup = BeautifulSoup(resp.text, "html.parser")
                for a in soup.find_all("a", href=True):
                    title = self.clean_text(a.get_text())
                    href = a["href"].strip()
                    if not title or len(title) < 20:
                        continue
                    if ".pdf" in href.lower() or "pdf" in href.lower():
                        continue
                    if any(skip in title.lower() for skip in ["cookie", "privacy", "terms", "subscribe", "contact", "powered by"]):
                        continue
                    articles.append({
                        "title": title,
                        "url": urljoin(url, href),
                        "summary": f"{self.SITE_NAME}: {title}",
                        "date": datetime.now(timezone.utc).isoformat(),
                        "source": url,
                        "scraped_at": datetime.now(timezone.utc).isoformat()
                    })
        except Exception as e:
            logger.debug(f"Direct HTML request failed: {e}")
        return articles

    def scrape_playwright(self, url: str) -> List[Dict[str, Any]]:
        """Fast Playwright with domcontentloaded (avoids networkidle timeout)."""
        if not PLAYWRIGHT_OK:
            return []
        articles = []
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(
                    headless=True,
                    args=[
                        "--disable-blink-features=AutomationControlled",
                        "--no-sandbox",
                    ]
                )
                ctx = browser.new_context(user_agent=self.headers["User-Agent"])
                page = ctx.new_page()
                if STEALTH_OK:
                    try:
                        Stealth().apply_stealth_sync(page)
                    except Exception:
                        pass
                logger.info(f"Navigating to {url} with Playwright...")
                page.goto(url, timeout=20000, wait_until="domcontentloaded")
                page.wait_for_timeout(3000)
                html = page.content()
                browser.close()
                soup = BeautifulSoup(html, "html.parser")
                for a in soup.find_all("a", href=True):
                    title = self.clean_text(a.get_text())
                    href = a["href"].strip()
                    if not title or len(title) < 20:
                        continue
                    if ".pdf" in href.lower() or "pdf" in href.lower():
                        continue
                    if any(skip in title.lower() for skip in ["cookie", "privacy", "terms", "subscribe", "contact", "powered by", "governance", "shareholder", "back to", "login", "sign"]):
                        continue
                    articles.append({
                        "title": title,
                        "url": urljoin(url, href),
                        "summary": f"{self.SITE_NAME}: {title}",
                        "date": datetime.now(timezone.utc).isoformat(),
                        "source": url,
                        "scraped_at": datetime.now(timezone.utc).isoformat()
                    })
        except Exception as e:
            logger.debug(f"Playwright error for {url}: {e}")
        return articles

    def scrape_yahoo_news(self) -> List[Dict[str, Any]]:
        """Priority 2: Official Financial News Page."""
        articles = []
        for sym in [self.TICKER, "LKE.AX"]:
            url = f"https://finance.yahoo.com/quote/{sym}/news/"
            try:
                resp = requests.get(url, headers=self.headers, timeout=10)
                if resp.status_code == 200:
                    soup = BeautifulSoup(resp.text, "html.parser")
                    for a in soup.select("section a, ul a, div a"):
                        title = self.clean_text(a.get_text())
                        href = a.get("href", "").strip()
                        if not title or len(title) < 20 or "/news/" not in href:
                            continue
                        articles.append({
                            "title": title,
                            "url": urljoin("https://finance.yahoo.com", href),
                            "summary": f"{self.SITE_NAME} News: {title}",
                            "date": datetime.now(timezone.utc).isoformat(),
                            "source": f"Yahoo Finance ({sym})",
                            "scraped_at": datetime.now(timezone.utc).isoformat()
                        })
            except Exception as e:
                logger.debug(f"Yahoo news page failed: {e}")
            if len(articles) >= self.max_articles:
                break
        return articles

    def scrape_google_news(self) -> List[Dict[str, Any]]:
        """Priority 3: Google News Web Page."""
        import xml.etree.ElementTree as ET
        articles = []
        url = "https://news.google.com/rss/search?q=%22Lake+Resources%22+OR+%22LLKKF%22&hl=en-US&gl=US&ceid=US:en"
        try:
            resp = requests.get(url, headers=self.headers, timeout=10)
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
                    # Clean source suffix from Google News title (e.g. ' - Reuters')
                    title = re.sub(r"\s+-\s+[^-]+$", "", title).strip()
                    if not title or len(title) < 15:
                        continue
                    articles.append({
                        "title": title,
                        "url": link or "https://news.google.com",
                        "summary": f"{self.SITE_NAME}: {title}",
                        "date": date_str,
                        "source": "Google News",
                        "scraped_at": datetime.now(timezone.utc).isoformat()
                    })
        except Exception as e:
            logger.debug(f"Google news error: {e}")
        return articles

    def run(self) -> List[Dict[str, Any]]:
        raw_candidates = []

        for url in self.urls:
            logger.info(f"Scraping shuru ki ja rahi hai URL ke liye: {url}")
            html_res = self.scrape_html(url)
            if html_res:
                raw_candidates.extend(html_res)

        if len(raw_candidates) < self.max_articles and PLAYWRIGHT_OK:
            for url in self.urls:
                pw_res = self.scrape_playwright(url)
                if pw_res:
                    raw_candidates.extend(pw_res)

        if len(raw_candidates) < self.max_articles:
            yahoo_res = self.scrape_yahoo_news()
            raw_candidates.extend(yahoo_res)

        if len(raw_candidates) < self.max_articles:
            gnews_res = self.scrape_google_news()
            raw_candidates.extend(gnews_res)

        # Deduplication
        seen = set()
        unique = []
        for art in raw_candidates:
            key = re.sub(r"[^a-zA-Z0-9]", "", art["title"].lower())
            if key not in seen:
                seen.add(key)
                unique.append(art)

        return unique[:self.max_articles]


if __name__ == "__main__":
    target_urls = [
        "https://investorhub.lakeresources.com.au/activity-updates"
    ]

    scraper = LakeResourcesScraper(urls=target_urls, max_articles=10)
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