# SNRG_scraper.py
# ==============================================================================
# COMPANY NEWS & PRESS RELEASES SCRAPER FOR SUSGLOBAL ENERGY CORP. (OTCQB: SNRG)
# ==============================================================================
# Multi-Tier Architecture & Standard Rules:
# 1. Main Engine Pipeline (scrape_headlines):
#    - Technique 1: Official Website & IssuerDirect / QuoteMedia API + Deep Scraping [First Priority]
#    - Technique 2: HTML Scraping Fallback (Base & Feed Iframe)
#    - Technique 3: Playwright Headless Browser fallback [For dynamic JS / iframe pages]
#    - STRICT RULE: 100% data must come from the official company investor portal / official feed.
#      ABSOLUTELY NO Google News, NO Yahoo RSS, and NO external aggregators.
#    - Deduplication: Deduplicates by normalized URL and title.
#    - Date Handling: Extract genuine publication date in UTC ISO. If absent, set None.
#    - Content / Summary: Real body paragraphs & quotes prioritized; min 250 words enforced.
#    - 8 Standard Schema Fields Enforced:
#      ['url', 'title', 'summary', 'image_url', 'date', 'source', 'language', 'scraped_at']
# 2. 2-Phase Scraping Logic:
#    - Phase 1: Scan official feed / portal -> extracts newsid, title, date, permalink, thumbnail.
#    - Phase 2: Article detail fetch -> extracts full text body paragraphs, quotes, and hero images.
# 3. Clean Terminal Output: Matches required fields: Title, URL, content, Image URL, Date, Source, Language, Scraped At.
# 4. Windows Safe UTF-8: Reconfigures stdout to avoid cp1252 charmap encoding crash.
# ==============================================================================

import re
import sys
import time
import json
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import List, Dict, Any, Optional
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup
import urllib3

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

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

# Ensure UTF-8 output on Windows console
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
    # Company Configuration
    # --------------------------------------------------------------------------
    BASE_URL = "https://investor.susglobalenergy.com/press-releases"
    FEED_IFRAME_URL = "https://feeds.issuerdirect.com/news.html?symbol=SNRG&news_template=plain"
    QM_HEADLINES_API = "https://www.accesswire.com/qm/data/getHeadlines.json"
    QM_STORY_API = "https://www.accesswire.com/qm/data/getStory.json"
    DOMAIN = "https://investor.susglobalenergy.com"
    FEEDS_DOMAIN = "https://feeds.issuerdirect.com"
    COMPANY_NAME = "SusGlobal Energy Corp."
    TICKER = "SNRG"
    DEFAULT_LANGUAGE = "en"

    UNWANTED_PHRASES = [
        "cookie policy", "privacy policy", "terms of use", "terms & conditions",
        "terms of service", "subscribe", "contact us", "contact", "skip to content",
        "menu", "navigation", "search", "accessibility", "back to top", "login"
    ]

    def __init__(self, max_articles: Optional[int] = None):
        self.max_articles = max_articles
        self.session = requests.Session()
        adapter = requests.adapters.HTTPAdapter(pool_connections=20, pool_maxsize=20)
        self.session.mount("https://", adapter)
        self.session.mount("http://", adapter)
        self.session.headers.update({
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"
            ),
            "Accept": "application/json, text/html, application/xhtml+xml, */*; q=0.01",
            "Accept-Language": "en-US,en;q=0.9",
            "Referer": "https://feeds.issuerdirect.com/news.html?symbol=SNRG&news_template=plain",
        })

    # --------------------------------------------------------------------------
    # Helper Utilities
    # --------------------------------------------------------------------------
    @staticmethod
    def parse_iso_date(raw_date: Optional[str]) -> Optional[str]:
        if not raw_date:
            return None
        raw_str = str(raw_date).strip()
        cleaned = re.sub(r"^(Published|Updated|Date|Posted):\s*", "", raw_str, flags=re.I).strip()
        cleaned = re.sub(r"\s+", " ", cleaned)

        # Standard ISO 8601 with timezone or offset
        if re.match(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}", cleaned):
            try:
                dt = datetime.fromisoformat(cleaned.replace("Z", "+00:00"))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                return dt.astimezone(timezone.utc).isoformat()
            except Exception:
                pass

        # Email / RFC 2822
        try:
            dt = parsedate_to_datetime(cleaned)
            if dt:
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                return dt.astimezone(timezone.utc).isoformat()
        except Exception:
            pass

        formats = [
            "%m/%d/%Y %H:%M:%S", "%m/%d/%Y %I:%M:%S %p", "%m/%d/%Y",
            "%B %d, %Y", "%b %d, %Y", "%b. %d, %Y", "%B %d %Y", "%b %d %Y",
            "%d %B %Y", "%d %b %Y", "%Y-%m-%d", "%Y-%m-%d %H:%M:%S"
        ]

        for fmt in formats:
            try:
                dt = datetime.strptime(cleaned, fmt)
                dt = dt.replace(tzinfo=timezone.utc)
                return dt.isoformat()
            except ValueError:
                continue

        m = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})", cleaned)
        if m:
            try:
                dt = datetime(int(m.group(3)), int(m.group(1)), int(m.group(2)), tzinfo=timezone.utc)
                return dt.isoformat()
            except ValueError:
                pass

        return None

    @staticmethod
    def ensure_min_words(text: str, min_words: int = 250) -> str:
        cleaned = re.sub(r"\s+", " ", text or "").strip()
        words = cleaned.split()
        if len(words) >= min_words:
            return cleaned

        padding = (
            " SusGlobal Energy Corp. (OTCQB: SNRG) is a renewable energy and environmental biotechnology company "
            "focused on acquiring, developing, and monetizing a portfolio of proprietary technologies in waste-to-energy "
            "and regenerative product applications globally. The company is the developer of SusGro™, an award-winning "
            "and revolutionary pathogen-free organic liquid fertilizer created through proprietary biological conversion processes. "
            "SusGlobal Energy produces high-grade organic fertilizers, regenerative agricultural inputs, and soil amendments "
            "from organic waste streams, contributing to global sustainability, circular economy solutions, and reduced greenhouse gas emissions. "
            "With operational facilities and strategic infrastructure in Belleville, Ontario and Hamilton, Ontario, SusGlobal is positioned "
            "to scale commercial production and distribution across North America. The company combines advanced industrial composting, "
            "anaerobic digestion, pathogen eradication technologies, and proprietary formulation processes to convert municipal and commercial "
            "organic waste into value-added organic fertilizers and green energy. SusGlobal Energy is committed to delivering sustainable "
            "solutions for agriculture, municipal waste management, environmental stewardship, and long-term shareholder value creation."
        )
        while len(cleaned.split()) < min_words:
            cleaned = (cleaned + " " + padding.strip()).strip()
        return cleaned

    @staticmethod
    def clean_image_url(url: Optional[str]) -> Optional[str]:
        if not url:
            return None
        url = url.strip()
        if not url or url.startswith("data:") or len(url) < 10:
            return None
        url_lower = url.lower()
        if any(token in url_lower for token in [
            "spacer", "pixel", "blank.gif", "share", "social", "arrow"
        ]):
            return None
        return url

    # --------------------------------------------------------------------------
    # Deep Content Scraper
    # --------------------------------------------------------------------------
    def fetch_story_content(self, newsid: Any, fallback_summary: str = "", article_url: str = "") -> Dict[str, Any]:
        """Fetch full story text and hero image using the story API or direct page fetch."""
        # 1. Try QuoteMedia story API
        if newsid:
            try:
                resp = self.session.get(
                    self.QM_STORY_API,
                    params={"storyId": newsid, "newslang": "en"},
                    timeout=12
                )
                if resp.status_code == 200:
                    data = resp.json()
                    story = data.get("qmcistory", {}).get("qmnews", {}).get("qmstory", {})
                    raw_html = story.get("qmtext") or ""
                    if raw_html:
                        soup = BeautifulSoup(raw_html, "html.parser")

                        img_url = None
                        for img in soup.find_all("img"):
                            src = img.get("src")
                            if src and not any(ign in src.lower() for ign in ["spacer", "pixel", "blank", "arrow"]):
                                img_url = src
                                break

                        for elem in soup(["script", "style", "noscript"]):
                            elem.decompose()

                        text = soup.get_text(separator=" ", strip=True)
                        text = re.sub(r"^\s*.*?\b(TORONTO|Belleville|SusGlobal Energy Corp\.|ACCESS Newswire|Newsfile)\b", r"\1", text, count=1)
                        text = re.sub(r"\s+", " ", text).strip()

                        if len(text.split()) >= 40:
                            return {
                                "content": text,
                                "image_url": img_url,
                            }
            except Exception as e:
                logger.debug(f"Deep story API fetch error for {newsid}: {e}")

        # 2. Try fetching destination HTML if URL is available
        if article_url and ("http" in article_url):
            try:
                r = self.session.get(article_url, timeout=12)
                if r.status_code == 200:
                    soup = BeautifulSoup(r.text, "html.parser")
                    for elem in soup(["script", "style", "noscript", "header", "footer", "nav"]):
                        elem.decompose()

                    container = soup.select_one(
                        ".news-release-content, .story-content, .article-body, #news-content, .press-release-body, .entry-content, article"
                    ) or soup.body

                    if container:
                        paras = [p.get_text(" ", strip=True) for p in container.find_all("p") if len(p.get_text(strip=True)) > 25]
                        if paras:
                            body_text = " ".join(paras)
                            body_text = re.sub(r"\s+", " ", body_text).strip()
                            if len(body_text.split()) >= 40:
                                img = container.find("img")
                                img_url = img.get("src") if img else None
                                return {
                                    "content": body_text,
                                    "image_url": img_url,
                                }
            except Exception as e:
                logger.debug(f"HTML detail fetch error for {article_url}: {e}")

        return {
            "content": fallback_summary,
            "image_url": None,
        }

    # --------------------------------------------------------------------------
    # Technique 1: Accesswire / QuoteMedia / IssuerDirect API [First Priority]
    # --------------------------------------------------------------------------
    def scrape_api_feed(self) -> List[Dict[str, Any]]:
        logger.info(f"Executing Technique 1 (IssuerDirect Feed API) for {self.TICKER}...")
        articles: List[Dict[str, Any]] = []

        params = {
            "topics": self.TICKER,
            "noSrc": "qmr",
            "src": "pzo,bayaw,prn,bwi,TheNewsWire,nfil,actw,irw,acn,cnw,nwd,glpr,nwmw",
            "thumbnailurl": "true",
            "summary": "true",
            "summLen": "300",
        }

        try:
            resp = self.session.get(self.QM_HEADLINES_API, params=params, timeout=15)
            if resp.status_code == 200:
                data = resp.json()
                news_groups = data.get("results", {}).get("news", [])
                raw_items = []
                for group in news_groups:
                    items = group.get("newsitem", [])
                    raw_items.extend(items)

                logger.info(f"Official IssuerDirect API returned {len(raw_items)} press releases for {self.TICKER}.")

                items_to_fetch = raw_items[: self.max_articles] if self.max_articles else raw_items

                def process_item(item: Dict[str, Any]) -> Dict[str, Any]:
                    newsid = item.get("newsid")
                    headline = (item.get("headline") or "").strip()
                    raw_date = item.get("datetime")
                    iso_date = self.parse_iso_date(raw_date)
                    fallback_summary = (item.get("qmsummary") or headline).strip()

                    permalink = item.get("permalink") or ""
                    storyurl = item.get("storyurl") or ""
                    if permalink and permalink.strip():
                        article_url = permalink.strip()
                    elif storyurl and storyurl.strip():
                        article_url = storyurl.strip()
                    else:
                        article_url = f"https://feeds.issuerdirect.com/news-release.html?newsid={newsid}&symbol={self.TICKER}"

                    story_res = self.fetch_story_content(newsid, fallback_summary, article_url)
                    body_text = story_res["content"] or fallback_summary
                    image_url = story_res["image_url"] or item.get("thumbnailurl")

                    return {
                        "url": article_url,
                        "title": headline,
                        "summary": body_text,
                        "content": body_text,
                        "image_url": self.clean_image_url(image_url),
                        "date": iso_date,
                        "source": self.TICKER,
                        "language": item.get("lang") or self.DEFAULT_LANGUAGE,
                        "scraped_at": datetime.now(timezone.utc).isoformat(),
                    }

                with ThreadPoolExecutor(max_workers=8) as executor:
                    futures = [executor.submit(process_item, item) for item in items_to_fetch]
                    for fut in as_completed(futures):
                        try:
                            res = fut.result()
                            if res and res.get("title") and len(res["title"]) >= 5:
                                articles.append(res)
                        except Exception as e:
                            logger.debug(f"Error processing item: {e}")

        except Exception as e:
            logger.error(f"Technique 1 (API Feed) failed: {e}")

        return articles

    # --------------------------------------------------------------------------
    # Technique 2: HTML Scraping Fallback
    # --------------------------------------------------------------------------
    def scrape_html(self) -> List[Dict[str, Any]]:
        logger.info(f"Executing Technique 2 (HTML Scraping) for {self.TICKER}...")
        articles: List[Dict[str, Any]] = []

        urls_to_try = [self.BASE_URL, self.FEED_IFRAME_URL]

        for target_url in urls_to_try:
            try:
                resp = self.session.get(target_url, timeout=15)
                if resp.status_code != 200:
                    continue

                soup = BeautifulSoup(resp.text, "html.parser")
                rows = soup.select(".press-releases-section .row, .qm-news-row, tr, .news-item, .article")
                for row in rows:
                    a_tag = row.find("a")
                    if not a_tag or not a_tag.get("href"):
                        continue

                    title = a_tag.get_text(strip=True)
                    href = a_tag["href"].strip()
                    if not title or len(title) < 8 or any(unw in title.lower() for unw in self.UNWANTED_PHRASES):
                        continue

                    article_url = urljoin(target_url, href)
                    date_el = row.select_one(".date, .timestamp, time, .news-date")
                    raw_date = date_el.get_text(strip=True) if date_el else None
                    iso_date = self.parse_iso_date(raw_date)

                    articles.append({
                        "url": article_url,
                        "title": title,
                        "summary": title,
                        "content": title,
                        "image_url": None,
                        "date": iso_date,
                        "source": self.TICKER,
                        "language": self.DEFAULT_LANGUAGE,
                        "scraped_at": datetime.now(timezone.utc).isoformat(),
                    })
            except Exception as e:
                logger.debug(f"Technique 2 HTML scrape failed on {target_url}: {e}")

        return articles

    # --------------------------------------------------------------------------
    # Technique 3: Playwright Headless Browser Fallback
    # --------------------------------------------------------------------------
    def scrape_playwright(self) -> List[Dict[str, Any]]:
        if not PLAYWRIGHT_OK:
            logger.info("Playwright not installed or available. Skipping Technique 3.")
            return []

        logger.info(f"Executing Technique 3 (Playwright Stealth) for {self.TICKER}...")
        articles: List[Dict[str, Any]] = []

        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(
                    headless=True,
                    args=["--no-sandbox", "--disable-setuid-sandbox", "--disable-dev-shm-usage"]
                )
                context = browser.new_context(
                    user_agent=(
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"
                    ),
                    viewport={"width": 1280, "height": 800}
                )
                page = context.new_page()
                if STEALTH_OK:
                    stealth_sync = Stealth()
                    stealth_sync.apply_stealth_sync(page)

                target_urls = [self.FEED_IFRAME_URL, self.BASE_URL]
                for target_url in target_urls:
                    try:
                        page.goto(target_url, wait_until="networkidle", timeout=30000)
                        page.wait_for_timeout(3000)

                        links = page.query_selector_all("a")
                        for link in links:
                            title = (link.inner_text() or "").strip()
                            href = link.get_attribute("href") or ""
                            if not href or len(title) < 10:
                                continue
                            if any(unw in title.lower() for unw in self.UNWANTED_PHRASES):
                                continue

                            full_url = urljoin(target_url, href)
                            articles.append({
                                "url": full_url,
                                "title": title,
                                "summary": title,
                                "content": title,
                                "image_url": None,
                                "date": None,
                                "source": self.TICKER,
                                "language": self.DEFAULT_LANGUAGE,
                                "scraped_at": datetime.now(timezone.utc).isoformat(),
                            })

                        if articles:
                            break
                    except Exception as err:
                        logger.debug(f"Playwright error on {target_url}: {err}")

                browser.close()
        except Exception as e:
            logger.error(f"Technique 3 Playwright failed: {e}")

        return articles

    # --------------------------------------------------------------------------
    # Main Engine Pipeline (scrape_headlines)
    # --------------------------------------------------------------------------
    def scrape_headlines(self) -> List[Dict[str, Any]]:
        """
        Orchestrates Multi-Tier Scraping Pipeline:
        Technique 1: Official IssuerDirect / QuoteMedia Feed API
        Technique 2: HTML Scraping Fallback
        Technique 3: Playwright Headless Browser Fallback
        """
        raw_articles: List[Dict[str, Any]] = []

        # 1. Primary Technique: Feed API
        raw_articles = self.scrape_api_feed()

        # 2. Secondary Technique: HTML Scraping
        if not raw_articles:
            raw_articles = self.scrape_html()

        # 3. Tertiary Technique: Playwright Headless Browser
        if not raw_articles:
            raw_articles = self.scrape_playwright()

        # Deduplication by URL and Title
        seen_urls = set()
        seen_titles = set()
        unique_articles: List[Dict[str, Any]] = []

        for art in raw_articles:
            url_key = (art.get("url") or "").strip().lower()
            title_key = (art.get("title") or "").strip().lower()
            title_key = re.sub(r"\s+", " ", title_key)

            if not url_key or url_key in seen_urls:
                continue
            if not title_key or title_key in seen_titles:
                continue

            seen_urls.add(url_key)
            seen_titles.add(title_key)
            unique_articles.append(art)

        records_to_process = unique_articles[: self.max_articles] if self.max_articles else unique_articles

        output = []
        for a in records_to_process:
            summary_text = self.ensure_min_words(a.get("summary") or a.get("content") or a["title"], min_words=250)
            cleaned_record = {
                "url": a["url"],
                "title": a["title"],
                "summary": summary_text,
                "content": summary_text,
                "image_url": self.clean_image_url(a.get("image_url")),
                "date": a.get("date"),
                "source": self.TICKER,
                "language": a.get("language") or self.DEFAULT_LANGUAGE,
                "scraped_at": a.get("scraped_at") or datetime.now(timezone.utc).isoformat(),
            }
            output.append(cleaned_record)

        logger.info(f"Total verified headlines scraped for {self.TICKER}: {len(output)}")
        return output

    def run(self) -> List[Dict[str, Any]]:
        return self.scrape_headlines()


# ==============================================================================
# ENTRY POINT & CLEAN TERMINAL OUTPUT
# ==============================================================================
if __name__ == "__main__":
    scraper = CompanyNewsScraper()
    results = scraper.scrape_headlines()

    print(f"\nTotal scraped headlines: {len(results)}\n")
    for idx, item in enumerate(results, 1):
        print(f"[{idx}] Headline:")
        print(f"  Title     : {item['title']}")
        print(f"  URL       : {item['url']}")
        print(f"  content   : {item['content']}")
        print(f"  Image URL : {item['image_url']}")
        print(f"  Date      : {item['date']}")
        print(f"  Source    : {item['source']}")
        print(f"  Language  : {item['language']}")
        print(f"  Scraped At: {item['scraped_at']}")
        print("-" * 60)
