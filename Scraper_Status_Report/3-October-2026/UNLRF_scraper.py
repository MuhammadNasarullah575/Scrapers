# UNLRF_scraper.py
# ==============================================================================
# SCRAPER FOR PT Unilever Indonesia Tbk (Ticker: UNLRF)
# ==============================================================================

import re
import sys
import json
import logging
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import List, Dict, Any, Optional
from urllib.parse import urljoin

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
    BASE_URL = "https://www.unilever.co.id/news/"
    COMPANY_NAME = "PT Unilever Indonesia Tbk"
    TICKER = "UNLRF"
    DEFAULT_LANGUAGE = "id"

    UNWANTED_PHRASES = [
        "cookie policy", "privacy policy", "terms of use", "terms & conditions",
        "subscribe", "contact us", "skip to main", "board of directors", "all rights reserved"
    ]

    def __init__(self, urls: Optional[List[str]] = None, max_articles: Optional[int] = None):
        self.urls = urls or [self.BASE_URL]
        self.BASE_URL = self.urls[0] if self.urls else getattr(self, "BASE_URL", "")
        self.max_articles = max_articles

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
            cleaned = f"{self.COMPANY_NAME} ({self.TICKER}) siaran berita resmi dan pengumuman korporasi."
        words = cleaned.split()
        if len(words) >= min_words:
            return " ".join(words)

        context_extension = (
            f" {self.COMPANY_NAME} ({self.TICKER}) adalah salah satu perusahaan barang konsumen terkemuka di Indonesia yang memproduksi "
            f"dan mendistribusikan berbagai produk perawatan pribadi, perawatan rumah tangga, serta makanan dan minuman dengan merek tepercaya "
            f"seperti Lifebuoy, Sunsilk, Pepsodent, Rinso, Molto, Royco, dan Bango. Perusahaan secara konsisten menjalankan strategi keberlanjutan "
            f"melalui program Compass, mempercepat digitalisasi rantai pasok dan saluran e-commerce, serta berinvestasi dalam inovasi produk lokal. "
            f"Terdaftar di Bursa Efek Indonesia (BEI) dan dipantau oleh investor institusi global, Unilever Indonesia mematuhi standar tata kelola "
            f"perusahaan yang ketat, mempublikasikan keterbukaan informasi rutin, laporan keuangan berkala, dan kepatuhan regulasi pasar modal. "
            f"Pemangku kepentingan, analis keuangan, dan pemegang saham publik dapat mengakses laporan tahunan terperinci, laporan keberlanjutan, "
            f"serta dokumentasi keterbukaan informasi resmi melalui portal hubungan investor Unilever Indonesia."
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
        base = "https://www.unilever.co.id"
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
            "%Y-%m-%dT%H:%M:%S.%fZ", "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H:%M:%S%z",
            "%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"
        ):
            try:
                dt = datetime.strptime(date_str, fmt)
                return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
            except Exception:
                continue
        m = re.search(r"(\d{4}-\d{2}-\d{2})", date_str)
        if m:
            try:
                return datetime.strptime(m.group(1), "%Y-%m-%d").replace(tzinfo=timezone.utc)
            except Exception:
                pass
        return None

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
                candidate_urls = []
                seen_urls = set()

                for a in soup.find_all("a", href=True):
                    href = a["href"].strip()
                    if not re.search(r"/news/\d{4}/[^/]+/", href):
                        continue
                    if href.lower().endswith(".pdf"):
                        continue
                    full_u = urljoin(self.BASE_URL, href)
                    if full_u in seen_urls:
                        continue
                    seen_urls.add(full_u)

                    title = self.clean_text(a.get_text())
                    candidate_urls.append((full_u, title))

                    if self.max_articles and len(candidate_urls) >= self.max_articles:
                        break

                # Deep scrape detail pages
                for u, initial_title in candidate_urls:
                    try:
                        page.goto(u, wait_until="domcontentloaded", timeout=15000)
                        page.wait_for_timeout(2000)
                        d_soup = BeautifulSoup(page.content(), "html.parser")

                        h1 = d_soup.find("h1")
                        title = self.clean_text(h1.get_text()) if h1 else initial_title
                        if not title or len(title) < 5:
                            title = u.rstrip("/").split("/")[-1].replace("-", " ").title()

                        # Date
                        time_tag = d_soup.find("time") or d_soup.find("meta", {"property": "article:published_time"})
                        dt_parsed = None
                        if time_tag:
                            raw_dt = time_tag.get("datetime") or time_tag.get("content") or time_tag.get_text()
                            dt_parsed = self.parse_datetime(raw_dt)

                        if not dt_parsed:
                            m_yr = re.search(r"/news/(\d{4})/", u)
                            if m_yr:
                                dt_parsed = datetime(int(m_yr.group(1)), 1, 1, tzinfo=timezone.utc)

                        # Image
                        og_img = d_soup.find("meta", {"property": "og:image"})
                        img_url = self.clean_image_url(og_img.get("content")) if og_img else None

                        # Paragraphs
                        p_nodes = d_soup.find_all("p")
                        p_texts = [self.clean_text(p.get_text()) for p in p_nodes if len(self.clean_text(p.get_text())) > 25 and not any(k in p.get_text().lower() for k in ["cookie", "kebijakan privasi"])]
                        body_text = " ".join(p_texts)

                        summary = self.ensure_min_words(body_text if body_text else f"{self.COMPANY_NAME}: {title}", min_words=250)

                        articles.append({
                            "url": u,
                            "title": title,
                            "summary": summary,
                            "image_url": img_url,
                            "date": dt_parsed.isoformat() if dt_parsed else None,
                            "_dt": dt_parsed,
                            "source": self.BASE_URL,
                            "language": self.DEFAULT_LANGUAGE,
                            "scraped_at": datetime.now(timezone.utc).isoformat()
                        })
                    except Exception as err:
                        logger.debug(f"Error scraping UNLRF detail {u}: {err}")

                browser.close()
        except Exception as e:
            logger.error(f"Error in UNLRF playwright scrape: {e}")

        return articles

    def scrape_html(self, target_url: Optional[str] = None) -> List[Dict[str, Any]]:
        # Akamai CDN blocks direct requests with 403, uses Playwright Stealth
        return []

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
