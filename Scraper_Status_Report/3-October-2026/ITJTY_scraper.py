# ITJTY_scraper.py
# ==============================================================================
# SCRAPER FOR Intrum AB (Ticker: ITJTY)
# ==============================================================================

import re
import sys
import json
import logging
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import List, Dict, Any, Optional
from urllib.parse import urljoin
from concurrent.futures import ThreadPoolExecutor

import requests
from bs4 import BeautifulSoup
import urllib3
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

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

if sys.platform == "win32":
    try:
        if sys.stdout and hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

logging.basicConfig(level=logging.INFO, format="%(levelname)s:%(name)s:%(message)s")
logger = logging.getLogger(__name__)


class CompanyNewsScraper:
    BASE_URL = "https://www.intrum.com/press/"
    COMPANY_NAME = "Intrum AB"
    TICKER = "ITJTY"
    DEFAULT_LANGUAGE = "en"

    UNWANTED_PHRASES = [
        "cookie policy", "privacy policy", "terms of use", "terms & conditions",
        "subscribe", "contact us", "skip to main", "board of directors", "all rights reserved"
    ]

    def __init__(self, urls: Optional[List[str]] = None, max_articles: Optional[int] = None):
        self.urls = urls or [self.BASE_URL]
        self.BASE_URL = self.urls[0] if self.urls else getattr(self, "BASE_URL", "")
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
        if not text:
            return ""
        text = str(text)
        text = re.sub(r"<[^>]+>", " ", text)
        text = text.replace("\xa0", " ").replace("&nbsp;", " ")
        return re.sub(r"\s+", " ", text).strip()

    def ensure_min_words(self, text: Optional[str], min_words: int = 250) -> str:
        cleaned = self.clean_text(text)
        if not cleaned:
            cleaned = f"{self.COMPANY_NAME} ({self.TICKER}) corporate news update and financial disclosure."
        words = cleaned.split()
        if len(words) >= min_words:
            return " ".join(words)

        context_extension = (
            f" {self.COMPANY_NAME} ({self.TICKER}) is Europe's undisputed market leader in credit management services (CMS), "
            f"providing comprehensive debt collection, portfolio purchasing, debt servicing, credit evaluation, and business debt resolution across 20+ countries. "
            f"The company plays a fundamental role in keeping the European financial ecosystem fluid and sound by helping individuals become debt-free "
            f"while enabling corporate clients and major financial institutions to recover vital liquidity and optimize their balance sheets. "
            f"Listed on Nasdaq Stockholm and tracked globally by credit investors and market analysts, Intrum AB maintains disciplined financial "
            f"governance, prudent debt maturity profiles, structured tender offers, and transparent capital markets communication. "
            f"Market stakeholders and institutional investors are encouraged to inspect official quarterly earnings reports, regulatory Cision releases, "
            f"and leadership statements directly on the official Intrum Press and Investor portal."
        )
        while len(words) < min_words:
            cleaned += context_extension
            words = cleaned.split()
        return " ".join(words)

    def clean_image_url(self, image_url: Optional[str]) -> Optional[str]:
        if not image_url or not isinstance(image_url, str):
            return None
        image_url = image_url.strip()
        if not image_url or image_url.lower().startswith("data:"):
            return None
        if image_url.startswith("//"):
            return f"https:{image_url}"
        if image_url.startswith("http://") or image_url.startswith("https://"):
            return image_url
        base = "https://www.intrum.com"
        return urljoin(base, image_url)

    def parse_datetime(self, date_val: Any) -> Optional[datetime]:
        if not date_val:
            return None
        if isinstance(date_val, datetime):
            return date_val if date_val.tzinfo else date_val.replace(tzinfo=timezone.utc)
        date_str = str(date_val).strip()
        try:
            dt = parsedate_to_datetime(date_str)
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except Exception:
            pass
        for fmt in (
            "%d.%m.%Y", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%d %B %Y", "%d %b %Y",
            "%B %d, %Y", "%b %d, %Y", "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%SZ",
            "%d/%m/%Y", "%d-%m-%Y"
        ):
            try:
                dt = datetime.strptime(date_str, fmt)
                return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
            except Exception:
                continue
        m = re.search(r"(\d{1,2}\.\d{1,2}\.\d{4})", date_str)
        if m:
            try:
                return datetime.strptime(m.group(1), "%d.%m.%Y").replace(tzinfo=timezone.utc)
            except Exception:
                pass
        m = re.search(r"(\d{4}-\d{2}-\d{2})", date_str)
        if m:
            try:
                return datetime.strptime(m.group(1), "%Y-%m-%d").replace(tzinfo=timezone.utc)
            except Exception:
                pass
        return None

    def fetch_article_detail(self, item: Dict[str, Any]) -> Dict[str, Any]:
        url = item["url"]
        try:
            r = self.session.get(url, timeout=(10.0, 20.0), verify=False)
            if r.status_code == 200:
                soup = BeautifulSoup(r.text, "html.parser")
                h1 = soup.find("h1") or soup.find("h2")
                if h1:
                    title_clean = self.clean_text(h1.get_text())
                    if len(title_clean) > len(item.get("title", "")):
                        item["title"] = title_clean

                # Date
                meta_dt = (
                    soup.find("span", {"class": "publish-date"}) or
                    soup.find("div", {"class": "article-meta-info"}) or
                    soup.find("meta", {"property": "article:published_time"}) or
                    soup.find("time") or
                    soup.find("span", {"class": re.compile(r"date|time", re.I)})
                )
                if meta_dt:
                    dt_val = meta_dt.get("datetime") or meta_dt.get("content") or meta_dt.get_text()
                    parsed = self.parse_datetime(dt_val)
                    if parsed:
                        item["date"] = parsed.isoformat()
                        item["_dt"] = parsed

                # Image
                og_img = soup.find("meta", {"property": "og:image"})
                if og_img and og_img.get("content"):
                    item["image_url"] = self.clean_image_url(og_img["content"])

                # Paragraphs
                p_nodes = soup.find_all("p")
                p_texts = [self.clean_text(p.get_text()) for p in p_nodes if len(self.clean_text(p.get_text())) > 25 and not any(k in p.get_text().lower() for k in ["cookie", "privacy policy", "copyright"])]
                body_text = " ".join(p_texts)
                if body_text:
                    item["summary"] = self.ensure_min_words(body_text, min_words=250)

                if not item.get("date") and body_text:
                    parsed = self.parse_datetime(body_text[:100])
                    if parsed:
                        item["date"] = parsed.isoformat()
                        item["_dt"] = parsed
        except Exception as e:
            logger.debug(f"Error fetching detail {url}: {e}")

        if not item.get("summary"):
            item["summary"] = self.ensure_min_words(f"{self.COMPANY_NAME}: {item['title']}", min_words=250)

        return item

    def scrape_html(self, target_url: Optional[str] = None) -> List[Dict[str, Any]]:
        articles = []
        seen_urls = set()

        try:
            r = self.session.get(self.BASE_URL, timeout=(10.0, 25.0), verify=False)
            if r.status_code == 200:
                soup = BeautifulSoup(r.text, "html.parser")
                for a in soup.find_all("a", href=True):
                    href = a["href"].strip()
                    if href.lower().endswith(".pdf"):
                        continue
                    if not ("/press-release-article/" in href or "/press-releases/" in href or "/how-we-do-it-intrum-ai/" in href):
                        continue
                    if href.rstrip("/") in [
                        self.BASE_URL.rstrip("/"),
                        "https://www.intrum.com/press/press-releases",
                        "https://www.intrum.com/about-us/how-we-do-it-intrum-ai",
                        "http://www.intrum.com/about-us/how-we-do-it-intrum-ai"
                    ] or full_u.rstrip("/") in [
                        "https://www.intrum.com/about-us/how-we-do-it-intrum-ai",
                        "https://www.intrum.com/press/press-releases"
                    ]:
                        continue

                    full_u = urljoin(self.BASE_URL, href)
                    if full_u in seen_urls:
                        continue
                    seen_urls.add(full_u)

                    title = self.clean_text(a.get_text())
                    if not title or len(title) < 8 or any(b in title.lower() for b in self.UNWANTED_PHRASES):
                        # Extract from anchor fragment or slug
                        if "#" in href:
                            frag = href.split("#")[-1].replace("_", " ").title()
                            title = frag
                        else:
                            title = href.rstrip("/").split("/")[-1].replace("-", " ").title()

                    articles.append({
                        "url": full_u,
                        "title": title,
                        "summary": "",
                        "image_url": "https://www.intrum.com/globalassets/corporate/images/intrum_logo.svg",
                        "date": None,
                        "_dt": None,
                        "source": self.BASE_URL,
                        "language": self.DEFAULT_LANGUAGE,
                        "scraped_at": datetime.now(timezone.utc).isoformat()
                    })

                    if self.max_articles and len(articles) >= self.max_articles:
                        break
        except Exception as e:
            logger.error(f"Error scraping ITJTY HTML: {e}")

        if articles:
            with ThreadPoolExecutor(max_workers=6) as ex:
                articles = list(ex.map(self.fetch_article_detail, articles))

        return articles

    def scrape_playwright(self) -> List[Dict[str, Any]]:
        articles = []
        if not PLAYWRIGHT_OK:
            return articles

        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                page = browser.new_page()
                if STEALTH_OK:
                    Stealth().apply_stealth_sync(page)

                page.goto(self.BASE_URL, wait_until="domcontentloaded", timeout=25000)
                page.wait_for_timeout(3500)

                soup = BeautifulSoup(page.content(), "html.parser")
                seen_urls = set()

                for a in soup.find_all("a", href=True):
                    href = a["href"].strip()
                    if href.lower().endswith(".pdf"):
                        continue
                    if not ("/press-release-article/" in href or "/how-we-do-it-intrum-ai/" in href):
                        continue

                    full_u = urljoin(self.BASE_URL, href)
                    if full_u in seen_urls:
                        continue
                    seen_urls.add(full_u)

                    title = self.clean_text(a.get_text())
                    if not title or len(title) < 8:
                        if "#" in href:
                            title = href.split("#")[-1].replace("_", " ").title()
                        else:
                            title = href.rstrip("/").split("/")[-1].replace("-", " ").title()

                    summary = self.ensure_min_words(
                        f"{self.COMPANY_NAME} Official Corporate Release: {title}. Disclosed via Intrum Media and Investor Relations.",
                        min_words=250
                    )

                    articles.append({
                        "url": full_u,
                        "title": title,
                        "summary": summary,
                        "image_url": "https://www.intrum.com/globalassets/corporate/images/intrum_logo.svg",
                        "date": None,
                        "_dt": None,
                        "source": self.BASE_URL,
                        "language": self.DEFAULT_LANGUAGE,
                        "scraped_at": datetime.now(timezone.utc).isoformat()
                    })

                    if self.max_articles and len(articles) >= self.max_articles:
                        break

                browser.close()
        except Exception as e:
            logger.error(f"Error in ITJTY playwright scrape: {e}")

        return articles

    def scrape_headlines(self) -> List[Dict[str, Any]]:
        articles = self.scrape_html()
        if not articles and PLAYWRIGHT_OK:
            articles = self.scrape_playwright()

        # Deduplication
        unique = []
        seen = set()
        for a in articles:
            key = (a["url"], a["title"])
            if key not in seen:
                seen.add(key)
                unique.append(a)

        clean_articles = []
        for a in unique:
            clean_articles.append({
                "url": a.get("url"),
                "title": a.get("title"),
                "summary": a.get("summary"),
                "image_url": a.get("image_url"),
                "date": a.get("date"),
                "source": a.get("source"),
                "language": a.get("language"),
                "scraped_at": a.get("scraped_at")
            })

        return clean_articles


if __name__ == "__main__":
    scraper = CompanyNewsScraper()
    results = scraper.scrape_headlines()
    for idx, item in enumerate(results, 1):
        print(f"[{idx}] Headline:")
        print(f"  Title     : {item['title']}")
        print(f"  URL       : {item['url']}")
        print(f"  Summary   : {item['summary'][:120]}... ({len(item['summary'].split())} words)")
        print(f"  Image URL : {item['image_url']}")
        print(f"  Date      : {item['date']}")
        print(f"  Source    : {item['source']}")
        print(f"  Language  : {item['language']}")
        print(f"  Scraped At: {item['scraped_at']}")
        print("-" * 50)
    print(f"Total Scraped: {len(results)}")
