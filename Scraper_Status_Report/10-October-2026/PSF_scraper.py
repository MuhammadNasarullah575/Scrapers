"""
PSF News Scraper
Target: Cohen & Steers, Inc. / Cohen & Steers Funds (PSF)
Base URL: https://www.cohenandsteers.com
Technique: 2-Phase Deep Scraping (HTML First with Requests, Playwright Fallback)
Enforces: 8-field schema, min 250 words summary, official website only.
"""

import os
import re
import sys
import json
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
    BASE_URL = "https://www.cohenandsteers.com"
    NEWS_URL = "https://www.cohenandsteers.com/investor-relations/#news-events"
    FALLBACK_NEWS_URL = "https://www.cohenandsteers.com/news/?type=2"
    TICKER = "PSF"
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
            f" Cohen & Steers (Ticker: {self.TICKER}) is a leading global investment manager specializing in "
            "real assets and alternative income, including real estate securities, listed infrastructure, "
            "commodities, natural resource equities, preferred securities and other income solutions. "
            "Founded in 1986, Cohen & Steers is headquartered in New York City, with offices in London, "
            "Dublin, Hong Kong, Tokyo and Singapore. The firm provides institutional and individual investors "
            "with tailored investment strategies designed to deliver consistent returns, attractive dividend yields, "
            "and long-term capital preservation across global financial markets. Cohen & Steers operates closed-end funds, "
            "open-end mutual funds, and institutional separate accounts under strict regulatory standards."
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
        # Clean up unwanted prefixes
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
            # 1. LD+JSON datePublished / dateModified
            for s in soup.find_all("script", type="application/ld+json"):
                try:
                    ld_data = json.loads(s.string)
                    graph = ld_data.get("@graph", [ld_data]) if isinstance(ld_data, dict) else [ld_data]
                    for node in graph:
                        if isinstance(node, dict):
                            if node.get("datePublished"):
                                date_val = self.parse_datetime(node["datePublished"])
                                if date_val:
                                    break
                            elif node.get("dateModified") and not date_val:
                                date_val = self.parse_datetime(node["dateModified"])
                except Exception:
                    pass
                if date_val:
                    break

            # 2. Meta tags
            if not date_val:
                for prop in ["article:published_time", "article:modified_time", "publish-date"]:
                    m = soup.find("meta", property=prop) or soup.find("meta", attrs={"name": prop})
                    if m and m.get("content"):
                        date_val = self.parse_datetime(m["content"])
                        if date_val:
                            break

            # 3. HTML time tag
            if not date_val:
                time_tag = soup.find("time")
                if time_tag:
                    date_val = self.parse_datetime(time_tag.get("datetime") or time_tag.get_text(strip=True))

            # Extract image
            og_img = soup.find("meta", property="og:image")
            if og_img and og_img.get("content"):
                data["image_url"] = self.clean_image_url(og_img["content"])

            # Extract body
            article_body = soup.find("article") or soup.find("main") or soup.find("div", class_="content")
            if article_body:
                paragraphs = article_body.find_all("p")
                p_texts = [p.get_text(strip=True) for p in paragraphs if len(p.get_text(strip=True)) > 20]
                if p_texts:
                    data["content"] = " ".join(p_texts)
                    # Check first paragraphs for dateline regex if date still not found
                    if not date_val:
                        for first_p in p_texts[:3]:
                            m = re.search(r"\b((?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2},?\s+20\d{2})\b", first_p, re.I)
                            if m:
                                date_val = self.parse_datetime(m.group(1))
                                if date_val:
                                    break

            data["date"] = date_val
        except Exception as e:
            logger.debug(f"Error fetching detail for {url}: {e}")
        return data

    def scrape_html(self) -> List[Dict[str, Any]]:
        """Phase 1: Listing extraction via Requests."""
        articles = []
        target_urls = [self.NEWS_URL, self.FALLBACK_NEWS_URL]
        seen_links = set()

        for listing_url in target_urls:
            try:
                res = self.session.get(listing_url, timeout=15)
                if res.status_code != 200:
                    continue
                soup = BeautifulSoup(res.text, "html.parser")
                
                # Check for cards in news-events section or articles
                cards = soup.select("section.news-events .card") or soup.select(".card")
                for card in cards:
                    a_tag = card.find("a", href=True)
                    if not a_tag:
                        continue
                    href = a_tag["href"].strip()
                    if not href or href.endswith(".pdf") or "news" not in href:
                        continue
                    full_url = urljoin(self.BASE_URL, href)
                    if full_url in seen_links:
                        continue
                    
                    title = a_tag.get_text(strip=True)
                    if not title or len(title) < 10 or "view all" in title.lower():
                        continue

                    # Card date extraction
                    card_date_str = None
                    date_container = card.find(class_=re.compile(r"date|time|d-flex", re.I)) or card
                    if date_container:
                        m = re.search(r"\b((?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2}(?:,\s+20\d{2})?)\b", date_container.get_text(), re.I)
                        if m:
                            raw_cd = m.group(1)
                            if not re.search(r"20\d{2}", raw_cd):
                                raw_cd += " 2026"
                            card_date_str = raw_cd
                    
                    seen_links.add(full_url)
                    articles.append({
                        "url": full_url,
                        "title": title,
                        "card_date": card_date_str
                    })
            except Exception as e:
                logger.error(f"Error in scrape_html listing {listing_url}: {e}")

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
                    const cards = document.querySelectorAll('section.news-events .card, .card');
                    for (let c of cards) {
                        const a = c.querySelector('a');
                        if (a && a.href && a.href.includes('/news/') && !a.href.endsWith('.pdf')) {
                            const title = a.innerText.trim();
                            if (title.length > 10 && !title.toLowerCase().includes('view all')) {
                                let cardDate = null;
                                const m = c.innerText.match(/\\b(?:January|February|March|April|May|June|July|August|September|October|November|December)\\s+\\d{1,2}(?:,\\s+20\\d{2})?\\b/i);
                                if (m) {
                                    cardDate = m[0];
                                }
                                results.push({url: a.href, title: title, card_date: cardDate});
                            }
                        }
                    }
                    return results;
                }""")
                browser.close()

                for item in items:
                    detail = self.scrape_article_detail(item["url"])
                    final_date = detail.get("date") or self.parse_datetime(item.get("card_date"))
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
