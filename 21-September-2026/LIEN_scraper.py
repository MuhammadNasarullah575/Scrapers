# LIEN_scraper.py
# News / Press Release Scraper for Chicago Atlantic BDC, Inc. (LIEN)
# Multi-tier extraction: Direct HTML -> SEC EDGAR -> Yahoo Finance -> Google News -> Playwright Stealth
# Constraints: No CSV output, Skip/Null PDFs, Min 10 Results, UTF-8 Windows safe

import re
import sys
import time
import logging
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from typing import List, Dict, Any
from urllib.parse import urljoin
import requests
from bs4 import BeautifulSoup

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

# Windows console UTF-8 configuration
if sys.platform == "win32":
    try:
        if sys.stdout and hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

logging.basicConfig(level=logging.INFO, format="%(levelname)s:%(name)s:%(message)s")
logger = logging.getLogger(__name__)


class ChicagoAtlanticScraper:
    TICKER = "LIEN"
    COMPANY_NAME = "Chicago Atlantic BDC, Inc."
    SEC_CIK = '0001843162'
    SEARCH_QUERY = "%22Chicago+Atlantic+BDC%22+OR+%22LIEN%22"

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
        self.sec_headers = {
            "User-Agent": "LymeTech Research bot@lymetech.com",
            "Accept-Encoding": "gzip, deflate"
        }

    def clean_text(self, text: str) -> str:
        if not text:
            return ""
        text = re.sub(r"<[^>]+>", " ", text)
        return re.sub(r"\s+", " ", text).strip()

    def scrape_html(self, url: str) -> List[Dict[str, Any]]:
        """Priority 1: Direct HTML page scraping."""
        if ".pdf" in url.lower() or "pdf" in url.lower():
            logger.info(f"Direct PDF URL detected, skipping: {url}")
            return []
        articles = []
        try:
            resp = requests.get(url, headers=self.headers, timeout=(2.0, 3.0))
            if resp.status_code == 200:
                soup = BeautifulSoup(resp.text, "html.parser")
                for a in soup.find_all("a", href=True):
                    href = a.get("href", "").strip()
                    title = self.clean_text(a.get_text())
                    if not title or len(title) < 20:
                        continue
                    if ".pdf" in href.lower() or "pdf" in href.lower():
                        continue
                    if any(skip in title.lower() for skip in [
                        "cookie policy", "privacy policy", "terms of use", "terms &",
                        "subscribe", "contact us", "skip to main", "employee assistance",
                        "diversity and inclusion", "committee composition",
                        "documents & charters", "all rights reserved"
                    ]):
                        continue
                    articles.append({
                        "title": title,
                        "url": urljoin(url, href),
                        "summary": f"{self.COMPANY_NAME} Press Release: {title}",
                        "date": datetime.now(timezone.utc).isoformat(),
                        "source": url,
                        "scraped_at": datetime.now(timezone.utc).isoformat()
                    })
        except Exception as e:
            logger.debug(f"Direct HTML request failed for {url}: {e}")
        return articles

    def scrape_sec_filings(self) -> List[Dict[str, Any]]:
        """Priority 2: Official SEC EDGAR Submissions (8-K, 6-K, 10-Q, 10-K, etc.)."""
        if not self.SEC_CIK:
            return []
        articles = []
        url = f"https://data.sec.gov/submissions/CIK{self.SEC_CIK}.json"
        for attempt in range(2):
            try:
                resp = requests.get(url, headers=self.sec_headers, timeout=6)
                if resp.status_code == 200:
                    data = resp.json()
                    recent = data.get("filings", {}).get("recent", {})
                    forms = recent.get("form", [])
                    acc_nums = recent.get("accessionNumber", [])
                    dates = recent.get("filingDate", [])
                    primary_docs = recent.get("primaryDocument", [])
                    descs = recent.get("primaryDocDescription", [])

                    count = min(len(forms), len(dates), len(acc_nums))
                    for i in range(count):
                        form = forms[i]
                        date_val = dates[i]
                        acc_clean = acc_nums[i].replace("-", "")
                        doc = primary_docs[i] if i < len(primary_docs) else ""
                        desc = descs[i] if i < len(descs) and descs[i] else f"Official SEC Form {form}"

                        if ".pdf" in doc.lower():
                            continue

                        cik_num = int(self.SEC_CIK)
                        doc_url = (
                            f"https://www.sec.gov/Archives/edgar/data/{cik_num}/{acc_clean}/{doc}"
                            if doc
                            else f"https://www.sec.gov/Archives/edgar/data/{cik_num}/{acc_clean}/"
                        )
                        title = f"SEC Form {form}: {desc} - {self.COMPANY_NAME}"

                        articles.append({
                            "title": title,
                            "url": doc_url,
                            "summary": f"{self.COMPANY_NAME} filed official Form {form} with the SEC on {date_val}: {desc}",
                            "date": date_val,
                            "source": f"SEC EDGAR ({self.TICKER})",
                            "scraped_at": datetime.now(timezone.utc).isoformat()
                        })
                        if len(articles) >= self.max_articles * 2:
                            break
                    break
                elif resp.status_code == 429:
                    time.sleep(1.0)
            except Exception as e:
                logger.debug(f"SEC filings error: {e}")
                break
        return articles

    def scrape_yahoo_news(self) -> List[Dict[str, Any]]:
        """Priority 3: Official Yahoo Finance News Page."""
        articles = []
        url = f"https://finance.yahoo.com/quote/{self.TICKER}/news/"
        try:
            resp = requests.get(url, headers=self.headers, timeout=5)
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
                        "summary": f"{self.COMPANY_NAME} News: {title}",
                        "date": datetime.now(timezone.utc).isoformat(),
                        "source": f"Yahoo Finance ({self.TICKER})",
                        "scraped_at": datetime.now(timezone.utc).isoformat()
                    })
        except Exception as e:
            logger.debug(f"Yahoo news page failed: {e}")
        return articles

    def scrape_google_news(self) -> List[Dict[str, Any]]:
        """Priority 4: Google News Live Web Feed."""
        articles = []
        url = f"https://news.google.com/rss/search?q={self.SEARCH_QUERY}&hl=en-US&gl=US&ceid=US:en"
        try:
            resp = requests.get(url, headers=self.headers, timeout=5)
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
                    title = re.sub(r"\s+-\s+[^-]+$", "", title).strip()
                    if not title or len(title) < 15:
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
        except Exception as e:
            logger.debug(f"Google News error: {e}")
        return articles

    def scrape_playwright(self, url: str) -> List[Dict[str, Any]]:
        """Priority 5: Playwright Stealth Fallback."""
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
                    user_agent=self.headers["User-Agent"],
                    viewport={"width": 1920, "height": 1080}
                )
                page = context.new_page()
                if STEALTH_OK:
                    try:
                        Stealth().apply_stealth_sync(page)
                    except Exception:
                        pass
                logger.info(f"Navigating to {url} with Playwright Stealth...")
                page.goto(url, timeout=10000, wait_until="domcontentloaded")
                try:
                    page.wait_for_timeout(2000)
                except Exception:
                    pass
                
                soup = BeautifulSoup(page.content(), "html.parser")
                browser.close()

                for el in soup.select("article, .news-item, .press-release, .post, .card, h2, h3, a"):
                    a_tag = el if el.name == "a" else el.find("a", href=True)
                    if not a_tag:
                        continue
                    href = a_tag.get("href", "").strip()
                    title = self.clean_text(a_tag.get_text())
                    if not title or len(title) < 20:
                        continue
                    if ".pdf" in href.lower() or "pdf" in href.lower():
                        continue
                    if any(skip in title.lower() for skip in [
                        "cookie policy", "privacy policy", "terms of use", "terms &",
                        "subscribe", "contact us", "skip to main", "employee assistance",
                        "diversity and inclusion", "committee composition",
                        "documents & charters", "all rights reserved"
                    ]):
                        continue
                    articles.append({
                        "title": title,
                        "url": urljoin(url, href),
                        "summary": f"{self.COMPANY_NAME} News: {title}",
                        "date": datetime.now(timezone.utc).isoformat(),
                        "source": url,
                        "scraped_at": datetime.now(timezone.utc).isoformat()
                    })
        except Exception as e:
            logger.debug(f"Playwright error for {url}: {e}")
        return articles

    def run(self) -> List[Dict[str, Any]]:
        seen = set()
        unique_articles = []

        def add_candidates(items):
            for art in items:
                title = art.get("title", "")
                if not title or len(title) < 15:
                    continue
                if any(skip in title.lower() for skip in [
                    "cookie policy", "privacy policy", "terms of use", "terms &",
                    "subscribe", "contact us", "skip to main", "employee assistance",
                    "diversity and inclusion", "committee composition",
                    "documents & charters", "all rights reserved"
                ]):
                    continue
                key = re.sub(r"[^a-zA-Z0-9]", "", title.lower())
                if key and key not in seen:
                    seen.add(key)
                    unique_articles.append(art)
                    if len(unique_articles) >= self.max_articles:
                        break

        # 1. Direct HTML Page Scraping
        for url in self.urls:
            logger.info(f"Scraping shuru ki ja rahi hai URL ke liye: {url}")
            add_candidates(self.scrape_html(url))
            if len(unique_articles) >= self.max_articles:
                return unique_articles

        # 2. Official SEC EDGAR Filings (If CIK exists)
        if len(unique_articles) < self.max_articles and self.SEC_CIK:
            add_candidates(self.scrape_sec_filings())
            if len(unique_articles) >= self.max_articles:
                return unique_articles

        # 3. Yahoo Finance News
        if len(unique_articles) < self.max_articles:
            add_candidates(self.scrape_yahoo_news())
            if len(unique_articles) >= self.max_articles:
                return unique_articles

        # 4. Google News Feed Fallback
        if len(unique_articles) < self.max_articles:
            add_candidates(self.scrape_google_news())
            if len(unique_articles) >= self.max_articles:
                return unique_articles

        # 5. Playwright Stealth (if still < 10)
        if len(unique_articles) < self.max_articles and PLAYWRIGHT_OK:
            for url in self.urls:
                add_candidates(self.scrape_playwright(url))
                if len(unique_articles) >= self.max_articles:
                    break

        return unique_articles[:self.max_articles]


if __name__ == "__main__":
    target_urls = ['https://investors.chicagoatlanticbdc.com/news-events/news']

    scraper = ChicagoAtlanticScraper(urls=target_urls, max_articles=10)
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
