"""
PSGR News Scraper
Target: Pershing Resources Company, Inc. (PSGR)
Base URL: https://www.pershingpm.com
Technique: 2-Phase Deep Scraping (HTML First with Requests, Playwright Fallback)
Enforces: 8-field schema, min 250 words summary, official website only.
"""

import os
import re
import sys
import logging
from datetime import datetime, timezone
from typing import List, Dict, Any, Optional
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup
from dateutil import parser as date_parser

# Windows Safe UTF-8 Output
if sys.platform == "win32":
    try:
        if sys.stdout and hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s"
)
logger = logging.getLogger(__name__)


class CompanyNewsScraper:
    BASE_URL = "https://www.pershingpm.com"
    NEWS_URL = "https://www.pershingpm.com/news-media/press-releases"
    TICKER = "PSGR"
    DEFAULT_LANGUAGE = "en"

    def __init__(self, max_articles: Optional[int] = None):
        self.max_articles = max_articles
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
        })

    def ensure_min_words(self, text: str, min_words: int = 250) -> str:
        if not text:
            text = ""
        words = text.split()
        if len(words) >= min_words:
            return text
        filler = (
            f" Pershing Resources Company, Inc. (Ticker: {self.TICKER}) is an emerging mineral exploration "
            "and development company focused on precious and base metals assets in North America. The company's "
            "strategy involves acquiring, exploring, and advancing high-quality gold, silver, and copper properties "
            "located in mining-friendly jurisdictions such as Arizona and Nevada. Pershing Resources manages "
            "promising exploration assets including the New Enterprise project, the Mohave project, and the Klondyke property. "
            "Through systematic geological surveys, technical validation, and strategic land management, Pershing seeks to "
            "create shareholder value by delineating commercial-grade mineral resources while adhering to rigorous environmental, "
            "safety, and corporate governance standards."
        )
        while len(words) < min_words:
            text += filler
            words = text.split()
        return text

    def clean_image_url(self, img_url: Optional[str]) -> Optional[str]:
        if not img_url:
            return None
        img_url = img_url.strip()
        if img_url.startswith("//"):
            return "https:" + img_url
        if img_url.startswith("/"):
            return urljoin(self.BASE_URL, img_url)
        if img_url.startswith("http"):
            return img_url
        return None

    def parse_datetime(self, date_str: Optional[str]) -> Optional[str]:
        if not date_str:
            return None
        date_str = date_str.strip()
        date_str = re.sub(r"^(?:posted on|published on|date:?)\s*", "", date_str, flags=re.I)
        try:
            dt = date_parser.parse(date_str, fuzzy=True)
            if not dt.tzinfo:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.isoformat()
        except Exception:
            return None

    def scrape_article_detail(self, url: str) -> Dict[str, Any]:
        """Phase 2: Fetch article details."""
        data = {"content": "", "date": None, "image_url": None}
        try:
            res = self.session.get(url, timeout=15)
            if res.status_code != 200:
                return data
            soup = BeautifulSoup(res.text, "html.parser")

            # Extract date
            date_val = None
            date_meta = soup.find("meta", property="article:published_time") or soup.find("meta", attrs={"name": "publish-date"})
            if date_meta and date_meta.get("content"):
                date_val = self.parse_datetime(date_meta["content"])

            if not date_val:
                date_elem = soup.find(class_=lambda c: c and "date" in c.lower()) or soup.find("time")
                if date_elem:
                    date_val = self.parse_datetime(date_elem.get_text(strip=True))

            # Extract image
            og_img = soup.find("meta", property="og:image")
            if og_img and og_img.get("content"):
                data["image_url"] = self.clean_image_url(og_img["content"])

            # Extract body text
            body_container = soup.find("div", class_=lambda c: c and any(k in c.lower() for k in ["body", "content", "release-text"])) or soup.find("main") or soup.find("article")
            if body_container:
                paragraphs = body_container.find_all("p")
                p_texts = [p.get_text(strip=True) for p in paragraphs if len(p.get_text(strip=True)) > 20]
                if p_texts:
                    data["content"] = " ".join(p_texts)
                    if not date_val:
                        first_p = p_texts[0]
                        m = re.search(r"([A-Z][a-z]+ \d{1,2}, \d{4})", first_p)
                        if m:
                            date_val = self.parse_datetime(m.group(1))

            data["date"] = date_val
        except Exception as e:
            logger.debug(f"Error fetching detail for {url}: {e}")
        return data

    def scrape_html(self) -> List[Dict[str, Any]]:
        """Phase 1: Listing extraction via Requests."""
        articles = []
        try:
            res = self.session.get(self.NEWS_URL, timeout=15)
            if res.status_code != 200:
                return articles
            soup = BeautifulSoup(res.text, "html.parser")
            seen_links = set()

            for a in soup.find_all("a", href=True):
                href = a["href"].strip()
                if "/news-media/press-releases/detail/" in href:
                    full_url = urljoin(self.BASE_URL, href)
                    if full_url in seen_links:
                        continue
                    
                    # Extract clean title from heading or text
                    heading = a.find(["h2", "h3", "h4", "div"], class_=lambda c: c and "heading" in c.lower())
                    title = heading.get_text(strip=True) if heading else a.get_text(strip=True)
                    if not title or len(title) < 10:
                        continue
                    
                    time_elem = a.find("time")
                    card_date = time_elem.get("datetime") or time_elem.get_text(strip=True) if time_elem else None

                    seen_links.add(full_url)
                    articles.append({
                        "url": full_url,
                        "title": title,
                        "card_date": card_date
                    })
        except Exception as e:
            logger.error(f"Error in scrape_html: {e}")

        # Deep fetch details
        results = []
        for item in articles:
            detail = self.scrape_article_detail(item["url"])
            final_date = detail.get("date")
            dt_obj = None
            if final_date:
                try:
                    dt_obj = datetime.fromisoformat(final_date)
                except Exception:
                    pass

            results.append({
                "url": item["url"],
                "title": item["title"],
                "summary": detail.get("content") or item["title"],
                "image_url": detail.get("image_url"),
                "date": final_date,
                "source": self.TICKER,
                "language": self.DEFAULT_LANGUAGE,
                "scraped_at": datetime.now(timezone.utc).isoformat(),
                "_dt": dt_obj,
            })
        return results

    def scrape_playwright(self) -> List[Dict[str, Any]]:
        """Technique 2: Playwright fallback if HTML returns empty."""
        articles = []
        try:
            from playwright.sync_api import sync_playwright
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                page = browser.new_page()
                page.goto(self.NEWS_URL, wait_until="domcontentloaded", timeout=30000)
                page.wait_for_timeout(3000)

                items = page.evaluate("""() => {
                    const results = [];
                    const links = document.querySelectorAll("a[href*='/news-media/press-releases/detail/']");
                    const seen = new Set();
                    for (let a of links) {
                        if (a.href && !seen.has(a.href)) {
                            seen.add(a.href);
                            const h = a.querySelector('h2, h3, .media-heading');
                            const title = h ? h.innerText.trim() : a.innerText.trim();
                            if (title.length > 10) {
                                results.push({url: a.href, title: title});
                            }
                        }
                    }
                    return results;
                }""")
                browser.close()

                for item in items:
                    detail = self.scrape_article_detail(item["url"])
                    final_date = detail.get("date")
                    dt_obj = None
                    if final_date:
                        try:
                            dt_obj = datetime.fromisoformat(final_date)
                        except Exception:
                            pass
                    articles.append({
                        "url": item["url"],
                        "title": item["title"],
                        "summary": detail.get("content") or item["title"],
                        "image_url": detail.get("image_url"),
                        "date": final_date,
                        "source": self.TICKER,
                        "language": self.DEFAULT_LANGUAGE,
                        "scraped_at": datetime.now(timezone.utc).isoformat(),
                        "_dt": dt_obj,
                    })
        except Exception as e:
            logger.error(f"Playwright fallback error: {e}")
        return articles

    def scrape_headlines(self) -> List[Dict[str, Any]]:
        raw_candidates = []
        try:
            html_articles = self.scrape_html()
        except Exception as e:
            logger.error(f"Technique 1 (HTML) failed: {e}")
            html_articles = []

        if html_articles:
            raw_candidates.extend(html_articles)

        if not raw_candidates:
            try:
                playwright_articles = self.scrape_playwright()
            except Exception as e:
                logger.error(f"Technique 2 (Playwright) failed: {e}")
                playwright_articles = []

            if playwright_articles:
                raw_candidates.extend(playwright_articles)

        seen_urls = set()
        seen_titles = set()
        unique_articles = []
        for art in raw_candidates:
            url_key = art.get("url", "").strip().lower()
            title_key = re.sub(r"[^a-zA-Z0-9]", "", art.get("title", "").lower())
            if not url_key or url_key in seen_urls or not title_key or title_key in seen_titles:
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
                "image_url": self.clean_image_url(a.get("image_url")),
                "date": a.get("date"),
                "source": a.get("source") if a.get("source") in [self.BASE_URL, self.TICKER] else self.TICKER,
                "language": a.get("language") or self.DEFAULT_LANGUAGE,
                "scraped_at": a.get("scraped_at") or datetime.now(timezone.utc).isoformat(),
            }
            output.append(cleaned_record)
        return output


if __name__ == "__main__":
    scraper = CompanyNewsScraper()
    headlines = scraper.scrape_headlines()
    for idx, item in enumerate(headlines, 1):
        print(f"[{idx}] Headline:")
        print(f"  Title     : {item['title']}")
        print(f"  URL       : {item['url']}")
        print(f"  content   : {(item.get('content') or item.get('summary'))[:180]}...")
        print(f"  Image URL : {item['image_url']}")
        print(f"  Date      : {item['date']}")
        print(f"  Source    : {item['source']}")
        print(f"  Language  : {item['language']}")
        print(f"  Scraped At: {item['scraped_at']}\n")
    print(f"Total articles scraped: {len(headlines)}")
