# ==============================================================================
# KNIFE RIVER CORPORATION NEWS SCRAPER (KNF.py)
# ==============================================================================

import re
import sys
import logging
from datetime import datetime, timezone
from typing import List, Dict, Any, Optional
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

# Playwright & Stealth imports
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

# Windows UTF-8 console encoding fix
if sys.platform == "win32":
    try:
        if sys.stdout and hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

logging.basicConfig(level=logging.INFO, format="%(levelname)s:%(name)s:%(message)s")
logger = logging.getLogger(__name__)


class KnifeRiverNewsScraper:
    COMPANY_NAME = "Knife River Corporation"
    TICKER = "KNF"

    UNWANTED_PHRASES = [
        "cookie policy", "privacy policy", "terms of use", "terms & conditions",
        "subscribe", "contact us", "contact", "skip to main", "menu", "search",
        "accessibility", "back to top", "login", "sign in"
    ]

    def __init__(self, urls: List[str], max_articles: int = 10):
        self.urls = urls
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

    def clean_text(self, text: Optional[str]) -> str:
        """HTML tags aur extra spaces ko clean karta hai."""
        if not text:
            return ""
        text = str(text)
        text = re.sub(r"<[^>]+>", " ", text)
        text = text.replace("\xa0", " ").replace("&nbsp;", " ")
        return re.sub(r"\s+", " ", text).strip()

    def is_valid_headline(self, title: str, href: str = "") -> bool:
        """Headline ko validate karta hai aur PDF links ko null/skip karta hai[cite: 22]."""
        if not title or len(title) < 15:
            return False
        # Rule 3: PDF links ko turant skip karein[cite: 22]
        if href and (".pdf" in href.lower() or "pdf" in href.lower()):
            return False
        lower = title.lower()
        if any(phrase in lower for phrase in self.UNWANTED_PHRASES):
            return False
        return True

    def scrape_html(self, url: str) -> List[Dict[str, Any]]:
        """Priority 1: Direct Web Page HTML Scraping via Requests & BeautifulSoup[cite: 22]."""
        if ".pdf" in url.lower() or "pdf" in url.lower():
            return []

        articles = []
        try:
            resp = requests.get(url, headers=self.headers, timeout=(3.0, 5.0))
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
                        "summary": f"{self.COMPANY_NAME} News: {title}",
                        "date": datetime.now(timezone.utc).isoformat(),
                        "source": url,
                    })
        except Exception as e:
            logger.debug(f"HTML scraping error for {url}: {e}")

        return articles

    def scrape_playwright(self, url: str) -> List[Dict[str, Any]]:
        """Priority 2: Playwright Stealth (agar page JavaScript-rendered ho)[cite: 22]."""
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
                        "--disable-setuid-sandbox"
                    ]
                )
                context = browser.new_context(
                    user_agent=self.headers["User-Agent"],
                    viewport={"width": 1920, "height": 1080}
                )
                page = context.new_page()

                if STEALTH_OK:
                    try:
                        Stealth().apply_stealth_sync(page)
                    except Exception:
                        pass

                print(f"Playwright Stealth ke sath navigate ho raha hai: {url}[cite: 22]")
                page.goto(url, timeout=15000, wait_until="domcontentloaded")
                page.wait_for_timeout(2000)

                soup = BeautifulSoup(page.content(), "html.parser")
                browser.close()

                for a in soup.find_all("a", href=True):
                    href = a.get("href", "").strip()
                    title = self.clean_text(a.get_text())

                    if not self.is_valid_headline(title, href):
                        continue

                    full_url = urljoin(url, href)
                    articles.append({
                        "title": title,
                        "url": full_url,
                        "summary": f"{self.COMPANY_NAME} News: {title}",
                        "date": datetime.now(timezone.utc).isoformat(),
                        "source": url,
                    })
        except Exception as e:
            logger.debug(f"Playwright error for {url}: {e}")

        return articles

    def run(self) -> List[Dict[str, Any]]:
        """Multiple links support aur deduplication ke sath main runner[cite: 22]."""
        seen_keys = set()
        unique_articles = []

        def add_candidates(items: List[Dict[str, Any]]):
            for art in items:
                title = art.get("title", "")
                if not self.is_valid_headline(title, art.get("url", "")):
                    continue
                norm_key = re.sub(r"[^a-zA-Z0-9]", "", title.lower())
                if norm_key and norm_key not in seen_keys:
                    seen_keys.add(norm_key)
                    unique_articles.append(art)
                    if len(unique_articles) >= self.max_articles:
                        break

        # Step 1: Pehle Direct HTML Scraping try karein (First Priority)[cite: 22]
        for url in self.urls:
            print(f"HTML Scraping shuru ki ja rahi hai URL ke liye: {url}[cite: 22]")
            add_candidates(self.scrape_html(url))
            if len(unique_articles) >= self.max_articles:
                return unique_articles[:self.max_articles]

        # Step 2: Agar articles kam hon toh Playwright Stealth use karein[cite: 22]
        if len(unique_articles) < self.max_articles and PLAYWRIGHT_OK:
            for url in self.urls:
                print(f"Playwright Stealth use kiya ja raha hai URL ke liye: {url}[cite: 22]")
                add_candidates(self.scrape_playwright(url))
                if len(unique_articles) >= self.max_articles:
                    break

        return unique_articles[:self.max_articles]


if __name__ == "__main__":
    # Aap yahan ek ya ek se zyada links pass kar sakte hain[cite: 22]
    target_urls = [
        "https://investors.kniferiver.com/news/default.aspx"
    ]

    scraper = KnifeRiverNewsScraper(urls=target_urls, max_articles=10)
    results = scraper.run()

    # Rule 4: Sirf Terminal par output dikhana hai, CSV mein save nahi karna[cite: 22]
    print(f"\nTotal scraped headlines: {len(results)}\n")
    for idx, item in enumerate(results, 1):
        print(f"[{idx}] Headline:")
        print(f"  Title     : {item['title']}")
        print(f"  URL       : {item['url']}")
        print(f"  Summary   : {item['summary']}")
        print(f"  Date      : {item['date']}")
        print(f"  Source    : {item['source']}")
        print("-" * 60)