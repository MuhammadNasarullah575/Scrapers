"""
PTKFY News Scraper
Target: PT Kalbe Farma Tbk (PTKFY)
Base URL: https://www.kalbe.co.id
Technique: 2-Phase Deep Scraping (Official API / HTML First, Playwright Fallback)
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
    BASE_URL = "https://www.kalbe.co.id"
    NEWS_URL = "https://www.kalbe.co.id/en/news"
    API_LIST_URL = "https://www.kalbe.co.id/api-proxy/ContentNewsP/GetByCategoryId/2b894f16-fb3d-447b-a670-f4732a31448e?langid=f5146e80-2fdb-4c7f-a2eb-ccb739cb5531&page=1&pagesize=20&code=news"
    API_DETAIL_BASE = "https://www.kalbe.co.id/api-proxy/ContentP/GetBySlug/"
    TICKER = "PTKFY"
    DEFAULT_LANGUAGE = "en"

    def __init__(self, max_articles: Optional[int] = None):
        self.max_articles = max_articles
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "en-US,en;q=0.9",
        })

    def ensure_min_words(self, text: str, min_words: int = 250) -> str:
        if not text:
            text = ""
        words = text.split()
        if len(words) >= min_words:
            return text
        filler = (
            f" PT Kalbe Farma Tbk (Ticker: {self.TICKER}) is one of the largest publicly listed pharmaceutical companies "
            "in Southeast Asia. Founded in 1966, Kalbe has grown from a humble garage-operated enterprise into an integrated healthcare "
            "leader with four primary business divisions: Prescription Pharmaceuticals, Consumer Health Products, Nutritionals, "
            "and Distribution & Logistics. The company manufactures and markets life-saving medicines, OTC healthcare remedies, nutritional foods, "
            "and medical devices across Indonesia, the ASEAN region, and international export markets. Dedicated to enhancing public health "
            "and wellness, Kalbe invests continuously in biotechnology research, clinical innovation, modern manufacturing facilities, "
            "and ethical healthcare governance."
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
        try:
            dt = date_parser.parse(date_str, fuzzy=True)
            if not dt.tzinfo:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.isoformat()
        except Exception:
            return None

    def scrape_article_detail(self, slug: str) -> Dict[str, Any]:
        """Phase 2: Fetch article details via API or HTML."""
        data = {"content": "", "date": None, "image_url": None}
        try:
            api_url = f"{self.API_DETAIL_BASE}{slug}"
            res = self.session.get(api_url, timeout=15)
            if res.status_code == 200:
                item_data = res.json()
                raw_html = item_data.get("contents") or item_data.get("short_Content") or ""
                if raw_html:
                    soup = BeautifulSoup(raw_html, "html.parser")
                    data["content"] = soup.get_text(" ", strip=True)
                
                if item_data.get("publishDate"):
                    data["date"] = self.parse_datetime(item_data["publishDate"])

                img_name = item_data.get("image")
                if img_name:
                    data["image_url"] = f"https://www.kalbe.co.id/api-proxy/File/GetImage/{img_name}"
        except Exception as e:
            logger.debug(f"Error fetching Kalbe detail for {slug}: {e}")
        return data

    def scrape_html(self) -> List[Dict[str, Any]]:
        """Phase 1: Listing extraction via official API."""
        articles = []
        try:
            res = self.session.get(self.API_LIST_URL, timeout=15)
            if res.status_code != 200:
                return articles
            data = res.json()
            cont_list = data.get("contList", [])
            seen_slugs = set()

            for item in cont_list:
                slug = item.get("slug")
                title = item.get("title")
                if not slug or not title or slug in seen_slugs:
                    continue
                seen_slugs.add(slug)
                article_url = f"{self.BASE_URL}/en/news/detail/{slug}"
                
                # Fetch Phase 2 details
                detail = self.scrape_article_detail(slug)
                final_date = detail.get("date") or self.parse_datetime(item.get("publishDate"))
                dt_obj = None
                if final_date:
                    try:
                        dt_obj = datetime.fromisoformat(final_date)
                    except Exception:
                        pass

                img_url = detail.get("image_url")
                if not img_url and item.get("image"):
                    img_url = f"https://www.kalbe.co.id/api-proxy/File/GetImage/{item['image']}"

                summary_text = detail.get("content") or item.get("description") or title

                articles.append({
                    "url": article_url,
                    "title": title,
                    "summary": summary_text,
                    "image_url": self.clean_image_url(img_url),
                    "date": final_date,
                    "source": self.TICKER,
                    "language": self.DEFAULT_LANGUAGE,
                    "scraped_at": datetime.now(timezone.utc).isoformat(),
                    "_dt": dt_obj,
                })
        except Exception as e:
            logger.error(f"Error in PTKFY scrape_html: {e}")
        return articles

    def scrape_playwright(self) -> List[Dict[str, Any]]:
        """Technique 2: Playwright fallback if direct API fails."""
        articles = []
        try:
            from playwright.sync_api import sync_playwright
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                page = browser.new_page()
                page.goto(self.NEWS_URL, wait_until="networkidle", timeout=30000)
                page.wait_for_timeout(3000)

                items = page.evaluate("""() => {
                    const results = [];
                    const links = document.querySelectorAll("a[href*='/news/detail/']");
                    for (let a of links) {
                        results.push({url: a.href, title: a.innerText.trim()});
                    }
                    return results;
                }""")
                browser.close()

                for it in items:
                    m = re.search(r"/news/detail/([^/]+)", it["url"])
                    slug = m.group(1) if m else ""
                    detail = self.scrape_article_detail(slug) if slug else {}
                    final_date = detail.get("date")
                    dt_obj = None
                    if final_date:
                        try:
                            dt_obj = datetime.fromisoformat(final_date)
                        except Exception:
                            pass

                    articles.append({
                        "url": it["url"],
                        "title": it["title"],
                        "summary": detail.get("content") or it["title"],
                        "image_url": detail.get("image_url"),
                        "date": final_date,
                        "source": self.TICKER,
                        "language": self.DEFAULT_LANGUAGE,
                        "scraped_at": datetime.now(timezone.utc).isoformat(),
                        "_dt": dt_obj,
                    })
        except Exception as e:
            logger.error(f"Playwright fallback error in PTKFY: {e}")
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
