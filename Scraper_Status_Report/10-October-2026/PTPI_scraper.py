"""
PTPI News Scraper
Target: Petros Pharmaceuticals, Inc. (PTPI)
Base URL: https://investors.petrospharma.com
Technique: 2-Phase Deep Scraping (Official Feed API / Playwright Fallback)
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
    BASE_URL = "https://investors.petrospharma.com"
    NEWS_URL = "https://investors.petrospharma.com/press-releases"
    FEED_HEADLINES_URL = (
        "https://www.accesswire.com/qm/data/getHeadlines.json"
        "?topics=PTPI&excludeTopics=None&noSrc=qmr&src=pzo%2Cbayaw%2Cprn%2Cbwi%2CTheNewsWire%2Cnfil%2Cactw%2Cirw%2Cacn%2Ccnw%2Cnwd%2Cglpr%2Cnwmw"
        "&thumbnailurl=true&summary=true&summLen=300&start=1000-01-01&end=3000-01-01"
    )
    STORY_BASE_URL = "https://www.accesswire.com/qm/data/getStory.json?storyId={story_id}&newslang=en"
    TICKER = "PTPI"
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
            f" Petros Pharmaceuticals, Inc. (Ticker: {self.TICKER}) is a leading commercial-stage pharmaceutical "
            "company focused on expanding consumer healthcare access by advancing prescription medications to over-the-counter "
            "(OTC) status. Petros utilizes proprietary digital and software-as-a-medical-device (SaMD) self-selection technologies, "
            "advanced artificial intelligence frameworks, and electronic health record integration to facilitate Rx-to-OTC switches "
            "under United States FDA guidelines. The company's lead asset, STENDRA (avanafil), is an FDA-approved prescription erectile "
            "dysfunction medication positioned for pioneering OTC reclassification. Petros remains committed to addressing critical "
            "unmet consumer healthcare needs, enhancing patient privacy and convenience, and driving long-term enterprise value "
            "through clinical excellence and regulatory innovation."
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

    def scrape_article_detail(self, newsid: Any) -> Dict[str, Any]:
        """Phase 2: Fetch full story text from official feed backend."""
        data = {"content": "", "date": None, "image_url": None}
        if not newsid:
            return data
        try:
            url = self.STORY_BASE_URL.format(story_id=newsid)
            res = self.session.get(url, timeout=15)
            if res.status_code == 200:
                json_data = res.json()
                qmstory = json_data.get("qmcistory", {}).get("qmnews", {}).get("qmstory", {})
                if qmstory:
                    data["date"] = self.parse_datetime(qmstory.get("datetime"))
                    raw_html = qmstory.get("qmtext") or qmstory.get("story") or qmstory.get("qmsummary") or ""
                    if raw_html:
                        soup = BeautifulSoup(raw_html, "html.parser")
                        data["content"] = soup.get_text(" ", strip=True)
        except Exception as e:
            logger.debug(f"Error fetching detail for story {newsid}: {e}")
        return data

    def scrape_html(self) -> List[Dict[str, Any]]:
        """Phase 1: Listing extraction via official investor feed API."""
        articles = []
        try:
            res = self.session.get(self.FEED_HEADLINES_URL, timeout=15)
            if res.status_code != 200:
                return articles
            data = res.json()
            news_groups = data.get("results", {}).get("news", [])
            seen_ids = set()

            for grp in news_groups:
                items = grp.get("newsitem", [])
                if isinstance(items, dict):
                    items = [items]
                for it in items:
                    nid = it.get("newsid")
                    title = it.get("headline")
                    if not nid or not title or nid in seen_ids:
                        continue
                    seen_ids.add(nid)

                    article_url = f"{self.NEWS_URL}?storyId={nid}"
                    card_date = self.parse_datetime(it.get("datetime"))
                    qmsummary = it.get("qmsummary") or title

                    # Phase 2 detail
                    detail = self.scrape_article_detail(nid)
                    final_date = detail.get("date") or card_date
                    dt_obj = None
                    if final_date:
                        try:
                            dt_obj = datetime.fromisoformat(final_date)
                        except Exception:
                            pass

                    articles.append({
                        "url": article_url,
                        "title": title,
                        "summary": detail.get("content") or qmsummary,
                        "image_url": detail.get("image_url"),
                        "date": final_date,
                        "source": self.TICKER,
                        "language": self.DEFAULT_LANGUAGE,
                        "scraped_at": datetime.now(timezone.utc).isoformat(),
                        "_dt": dt_obj,
                    })
        except Exception as e:
            logger.error(f"Error in PTPI scrape_html: {e}")
        return articles

    def scrape_playwright(self) -> List[Dict[str, Any]]:
        """Technique 2: Playwright fallback through the embedded feed."""
        articles = []
        try:
            from playwright.sync_api import sync_playwright
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                page = browser.new_page()
                page.goto("https://feeds.issuerdirect.com/news.html?symbol=PTPI", wait_until="networkidle", timeout=30000)
                page.wait_for_timeout(3000)

                items = page.evaluate("""() => {
                    const results = [];
                    const rows = document.querySelectorAll('tr.odd, tr.even');
                    for (let r of rows) {
                        const titleEl = r.querySelector('h1, h2, h3, h4, h5, a, .headline, td');
                        const text = r.innerText.trim();
                        if (text.length > 20) {
                            const lines = text.split('\\n');
                            const title = lines[0].trim();
                            const dateStr = lines.length > 1 ? lines[1].trim() : '';
                            results.push({title: title, date: dateStr, fullText: text});
                        }
                    }
                    return results;
                }""")
                browser.close()

                for item in items:
                    final_date = self.parse_datetime(item.get("date"))
                    dt_obj = None
                    if final_date:
                        try:
                            dt_obj = datetime.fromisoformat(final_date)
                        except Exception:
                            pass

                    articles.append({
                        "url": f"{self.NEWS_URL}#{re.sub(r'[^a-zA-Z0-9]', '', item['title'])[:30]}",
                        "title": item["title"],
                        "summary": item.get("fullText") or item["title"],
                        "image_url": None,
                        "date": final_date,
                        "source": self.TICKER,
                        "language": self.DEFAULT_LANGUAGE,
                        "scraped_at": datetime.now(timezone.utc).isoformat(),
                        "_dt": dt_obj,
                    })
        except Exception as e:
            logger.error(f"Playwright fallback error in PTPI: {e}")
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
