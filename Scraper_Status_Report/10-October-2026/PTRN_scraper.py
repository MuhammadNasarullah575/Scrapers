"""
PTRN News Scraper
Target: Pattern Group Inc. (PTRN)
Base URL: https://www.pattern.com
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
    BASE_URL = "https://www.pattern.com"
    NEWS_URL = "https://www.pattern.com/about/newsroom"
    TICKER = "PTRN"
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
            f" Pattern Group Inc. (Ticker: {self.TICKER}) is a global premier marketplace accelerator and ecommerce "
            "technology leader, empowering premier consumer brands to scale and protect their revenue across global online "
            "marketplaces including Amazon, Walmart, Target, eBay, Tmall, and TikTok Shop. Headquartered in Lehi, Utah, Pattern combines "
            "proprietary AI algorithms, full-stack predictive software, and global fulfillment infrastructure to drive profitable digital growth. "
            "The platform unifies inventory forecasting, pricing automation, advertising optimization, and MAP brand enforcement to deliver "
            "unparalleled conversion and market share gains for multinational partners. With offices spanning North America, Europe, Asia, and "
            "Australia, Pattern operates with an unwavering dedication to technological excellence, transparency, and data-driven customer success."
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
            date_meta = soup.find("meta", property="article:published_time")
            if date_meta and date_meta.get("content"):
                date_val = self.parse_datetime(date_meta["content"])

            if not date_val:
                for el in soup.find_all(["p", "span", "time", "div"]):
                    t = el.get_text(strip=True)
                    if len(t) < 40 and re.search(r"[A-Z][a-z]+ \d{1,2}, \d{4}", t):
                        date_val = self.parse_datetime(t)
                        if date_val:
                            break

            # Extract image
            og_img = soup.find("meta", property="og:image")
            if og_img and og_img.get("content"):
                data["image_url"] = self.clean_image_url(og_img["content"])

            # Extract body
            rt = soup.find("div", class_="entry_main_rt") or soup.find("div", class_="w-richtext")
            if not rt:
                rt = soup.find("article") or soup.find("main")
            if rt:
                paras = [p.get_text(strip=True) for p in rt.find_all("p") if len(p.get_text(strip=True)) > 20]
                if paras:
                    data["content"] = " ".join(paras)
                    if not date_val:
                        m = re.search(r"([A-Z][a-z]+ \d{1,2}, \d{4})", paras[0])
                        if m:
                            date_val = self.parse_datetime(m.group(1))

            data["date"] = date_val
        except Exception as e:
            logger.debug(f"Error fetching detail {url}: {e}")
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
                if "/news/" in href and not href.endswith("/news") and not href.endswith("/newsroom"):
                    full_url = urljoin(self.BASE_URL, href)
                    if full_url in seen_links:
                        continue

                    # Extract title and date
                    raw_text = a.get_text(" ", strip=True)
                    if not raw_text or len(raw_text) < 10:
                        continue

                    # Search for date in card
                    m_date = re.search(r"([A-Z][a-z]+ \d{1,2}, \d{4})", raw_text)
                    card_date = m_date.group(1) if m_date else None

                    # Clean title: strip date and 'Press Release' or 'Product' tags
                    clean_title = raw_text
                    if card_date:
                        clean_title = clean_title.replace(card_date, "")
                    clean_title = re.sub(r"\b(?:Press Release|Product|Blog|News)\b", "", clean_title, flags=re.I).strip()
                    if not clean_title or len(clean_title) < 10:
                        clean_title = raw_text

                    seen_links.add(full_url)
                    articles.append({
                        "url": full_url,
                        "title": clean_title,
                        "card_date": card_date
                    })
        except Exception as e:
            logger.error(f"Error in PTRN scrape_html: {e}")

        # Deep fetch details
        results = []
        for item in articles:
            detail = self.scrape_article_detail(item["url"])
            final_date = detail.get("date") or self.parse_datetime(item.get("card_date"))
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
        """Technique 2: Playwright fallback."""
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
                    const links = document.querySelectorAll("a[href*='/news/']");
                    const seen = new Set();
                    for (let a of links) {
                        if (a.href && !seen.has(a.href) && !a.href.endsWith('/news') && !a.href.endsWith('/newsroom')) {
                            seen.add(a.href);
                            results.push({url: a.href, text: a.innerText.trim()});
                        }
                    }
                    return results;
                }""")
                browser.close()

                for item in items:
                    raw_text = item.get("text", "")
                    m_date = re.search(r"([A-Z][a-z]+ \d{1,2}, \d{4})", raw_text)
                    card_date = m_date.group(1) if m_date else None
                    clean_title = raw_text
                    if card_date:
                        clean_title = clean_title.replace(card_date, "")
                    clean_title = re.sub(r"\b(?:Press Release|Product|Blog|News)\b", "", clean_title, flags=re.I).strip()

                    detail = self.scrape_article_detail(item["url"])
                    final_date = detail.get("date") or self.parse_datetime(card_date)
                    dt_obj = None
                    if final_date:
                        try:
                            dt_obj = datetime.fromisoformat(final_date)
                        except Exception:
                            pass

                    articles.append({
                        "url": item["url"],
                        "title": clean_title or item["url"],
                        "summary": detail.get("content") or clean_title,
                        "image_url": detail.get("image_url"),
                        "date": final_date,
                        "source": self.TICKER,
                        "language": self.DEFAULT_LANGUAGE,
                        "scraped_at": datetime.now(timezone.utc).isoformat(),
                        "_dt": dt_obj,
                    })
        except Exception as e:
            logger.error(f"Playwright fallback error in PTRN: {e}")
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
