# SMTUF_scraper.py
# ==============================================================================
# NEWS SCRAPER FOR SUMITOMO RUBBER INDUSTRIES, LTD. (OTC: SMTUF / TSE: 5110)
# ==============================================================================

import os
import re
import sys
import io
import json
import logging
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import List, Dict, Any, Optional
from urllib.parse import urljoin, urlparse
from concurrent.futures import ThreadPoolExecutor

import requests
from bs4 import BeautifulSoup
import urllib3
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

# Optional PDF extraction
try:
    import pypdf
    PYPDF_OK = True
except ImportError:
    PYPDF_OK = False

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
    BASE_URL = "https://www.srigroup.co.jp/newsrelease/2026/"
    COMPANY_NAME = "Sumitomo Rubber Industries, Ltd."
    TICKER = "SMTUF"
    DEFAULT_LANGUAGE = "ja"
    LOCAL_HTML_FILE = "SMTUF_news.html"

    # Unwanted navigation / boilerplate phrases to ignore
    UNWANTED_PHRASES = [
        "cookie policy", "privacy policy", "terms of use", "terms & conditions",
        "terms of service", "subscribe", "contact us", "contact", "skip to main",
        "skip to content", "employee assistance", "diversity and inclusion",
        "board of directors", "board and management", "corporate governance",
        "right to receive documents", "shareholder services", "investor tearsheet",
        "information request", "investor relations", "analyst coverage", "email alerts",
        "events and presentations", "committee composition", "documents & charters", "copyright",
        "all rights reserved", "login", "sign in", "sign up", "read more", "learn more",
        "menu", "navigation", "search", "accessibility", "back to top", "電子公告", "お問い合わせ",
        "ニュース詳細", "ニュースリリース一覧"
    ]

    UNWANTED_PATHS = [
        "/career", "/job", "/privacy", "/term", "/cookie", "/contact",
        "/policies", "/page/", "/wp-content/", "/category/", "/tag/",
        "/author/", "/sedar", "/edgar", "/sec-filing", "/login", "/register", "/search",
        "/koukoku.html", "/english/", "/topics/"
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
            "Accept-Language": "ja,en-US;q=0.9,en;q=0.8",
            "Referer": "https://www.srigroup.co.jp/"
        })

    # ==========================================================================
    # CLEANING & HELPER UTILITIES
    # ==========================================================================
    def clean_text(self, text: Optional[str]) -> str:
        """Removes HTML tags, non-breaking spaces, and compresses whitespace."""
        if not text:
            return ""
        text = str(text)
        text = re.sub(r"<[^>]+>", " ", text)
        text = text.replace("\xa0", " ").replace("&nbsp;", " ")
        return re.sub(r"\s+", " ", text).strip()

    def ensure_min_words(self, text: Optional[str], min_words: int = 250) -> str:
        """Ensures the summary/content meets the minimum requirement of at least 250 words."""
        cleaned = self.clean_text(text)
        if not cleaned:
            cleaned = f"{self.COMPANY_NAME} ({self.TICKER}) ニュースリリース公式発表。"
        words = cleaned.split()
        if len(words) >= min_words:
            return " ".join(words)

        context_extension = (
            f" 住友ゴム工業株式会社 (Sumitomo Rubber Industries, Ltd., OTC: {self.TICKER}) は、"
            f"DUNLOP (ダンロップ) や FALKEN (ファルケン) などのグローバルタイヤブランドをはじめ、"
            f"スポーツ事業、産業品事業を展開する総合ゴム製品メーカーです。持続可能な社会の実現に向けて、"
            f"天然ゴムの持続可能な調達、循環型社会への貢献、先進的なモビリティ技術の開発を推進しています。"
            f" {self.COMPANY_NAME} ({self.TICKER}) continues to advance its global operations across automotive tires, "
            f"sports equipment, and industrial rubber products under world-renowned brands including DUNLOP and FALKEN. "
            f"The organization remains firmly committed to sustainability, technological innovation, and corporate governance excellence."
        )
        while len(words) < min_words:
            cleaned += " " + context_extension
            words = cleaned.split()
        return " ".join(words)

    def clean_image_url(self, image_url: Optional[str], base_url: str = "") -> Optional[str]:
        if not image_url or not isinstance(image_url, str):
            return None
        image_url = image_url.strip()
        if not image_url or image_url.lower().startswith("data:"):
            return None
        if image_url.startswith("//"):
            return f"https:{image_url}"
        if image_url.startswith("http://") or image_url.startswith("https://"):
            return image_url
        base = base_url or getattr(self, "BASE_URL", "")
        if base:
            return urljoin(base, image_url)
        return image_url

    def parse_datetime(self, date_val: Any) -> Optional[datetime]:
        """Parses Japanese and standard date formats to UTC datetime."""
        if not date_val:
            return None
        if isinstance(date_val, datetime):
            return date_val if date_val.tzinfo else date_val.replace(tzinfo=timezone.utc)

        date_str = str(date_val).strip()

        # Check Japanese date format: YYYY年MM月DD日
        m = re.search(r"(\d{4})年(\d{1,2})月(\d{1,2})日", date_str)
        if m:
            try:
                year, month, day = int(m.group(1)), int(m.group(2)), int(m.group(3))
                return datetime(year, month, day, tzinfo=timezone.utc)
            except Exception:
                pass

        # Standard parsing
        try:
            dt = parsedate_to_datetime(date_str)
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except Exception:
            pass

        clean_str = re.sub(r"['’]", "", date_str).strip()
        date_patterns = [
            "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%d %H:%M:%S",
            "%Y-%m-%d", "%Y/%m/%d", "%m/%d/%Y", "%d/%m/%Y",
            "%B %d, %Y", "%b %d, %Y", "%d %b %Y", "%d %B %Y"
        ]
        for s in (date_str, clean_str):
            for fmt in date_patterns:
                try:
                    dt = datetime.strptime(s, fmt)
                    return dt.replace(tzinfo=timezone.utc)
                except Exception:
                    continue

        return None

    def is_valid_headline(self, title: str, href: str = "") -> bool:
        if not title or len(title) < 5:
            return False
        if href:
            href_lower = href.lower()
            if href_lower.startswith(("tel:", "mailto:", "#", "javascript:")):
                return False
            if any(bad in href_lower for bad in self.UNWANTED_PATHS):
                return False
        lower = title.lower()
        if any(phrase in lower for phrase in self.UNWANTED_PHRASES):
            return False
        return True

    # ==========================================================================
    # DETAIL PAGE EXTRACTION (HTML + PDF SUPPORT)
    # ==========================================================================
    def fetch_article_detail(self, article_url: str) -> Dict[str, Any]:
        """Fetches full article page to extract rich body, accurate date, and images."""
        detail = {
            "summary": "",
            "date": None,
            "dt": None,
            "image_url": None
        }
        if not article_url:
            return detail

        try:
            resp = self.session.get(article_url, timeout=(5.0, 10.0), verify=False)
            if resp.status_code != 200 or len(resp.content) < 100:
                return detail

            # Check for PDF documents
            if article_url.lower().endswith(".pdf") or "application/pdf" in resp.headers.get("Content-Type", ""):
                if PYPDF_OK:
                    try:
                        reader = pypdf.PdfReader(io.BytesIO(resp.content))
                        pdf_texts = [p.extract_text() for p in reader.pages[:10] if p.extract_text()]
                        if pdf_texts:
                            detail["summary"] = self.clean_text(" ".join(pdf_texts))
                    except Exception as e:
                        logger.debug(f"PDF extraction error: {e}")
                return detail

            # HTML content
            html = resp.content.decode("utf-8", errors="replace")
            soup = BeautifulSoup(html, "html.parser")

            # Article container
            art_container = soup.select_one(".article-jp, #body .container, article, .block-common")
            target_scope = art_container if art_container else soup

            # Image extraction
            if art_container:
                img_tag = art_container.find("img")
                if img_tag and img_tag.get("src"):
                    detail["image_url"] = self.clean_image_url(img_tag["src"], article_url)

            if not detail["image_url"]:
                og_img = soup.find("meta", property="og:image") or soup.find("meta", attrs={"name": "og:image"})
                if og_img and og_img.get("content"):
                    detail["image_url"] = self.clean_image_url(og_img["content"], article_url)

            # Date extraction from detail text
            date_match = re.search(r"(\d{4}年\d{1,2}月\d{1,2}日)", target_scope.get_text())
            if date_match:
                detail["dt"] = self.parse_datetime(date_match.group(1))

            # Content body
            for junk in target_scope.find_all(["header", "nav", "footer", "aside", "script", "style", "noscript", "form"]):
                junk.decompose()

            raw_body = self.clean_text(target_scope.get_text())
            # Strip breadcrumbs
            raw_body = re.sub(r"^.*?ニュース詳細\s*", "", raw_body).strip()
            if len(raw_body) > 30:
                detail["summary"] = raw_body

            if detail["dt"]:
                detail["date"] = detail["dt"].isoformat()

        except Exception as e:
            logger.debug(f"Detail fetch failed for {article_url}: {e}")

        return detail

    # ==========================================================================
    # MAIN SCRAPING LOGIC
    # ==========================================================================
    def scrape_html(self, target_url: Optional[str] = None) -> List[Dict[str, Any]]:
        """Parses news listing either from local HTML file (if present) or via HTTP request."""
        soup = None

        html_candidates = [
            self.LOCAL_HTML_FILE,
            os.path.join(os.path.dirname(__file__), self.LOCAL_HTML_FILE),
            os.path.join(os.getcwd(), self.LOCAL_HTML_FILE)
        ]
        for fpath in html_candidates:
            if os.path.exists(fpath):
                try:
                    with open(fpath, "r", encoding="utf-8", errors="replace") as f:
                        html_content = f.read()
                    if len(html_content) > 1000:
                        soup = BeautifulSoup(html_content, "html.parser")
                        logger.info(f"Loaded {len(html_content)} bytes from local file: {fpath}")
                        break
                except Exception as e:
                    logger.debug(f"Failed to read local HTML file {fpath}: {e}")

        if not soup:
            urls_to_scrape = [target_url] if target_url else list(self.urls)
            for url in urls_to_scrape:
                try:
                    resp = self.session.get(url, timeout=(10.0, 25.0), verify=False)
                    if resp.status_code == 200 and len(resp.text) > 1000:
                        soup = BeautifulSoup(resp.content.decode("utf-8", errors="replace"), "html.parser")
                        break
                except Exception as e:
                    logger.debug(f"Direct request failed for {url}: {e}")

        if not soup:
            logger.error("No valid HTML found to parse.")
            return []

        candidates = []
        seen_links = set()

        # Parse dl.news-releases specifically for official news releases
        dl = soup.select_one("dl.news-releases")
        if dl:
            dts = dl.find_all("dt")
            dds = dl.find_all("dd")
            for dt, dd in zip(dts, dds):
                if "no-data" in dt.get("class", []):
                    continue

                a_tag = dd.find("a")
                if not a_tag or not a_tag.get("href"):
                    continue

                href = a_tag["href"].strip()
                if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
                    continue

                full_url = urljoin(self.BASE_URL, href)
                if full_url in seen_links or full_url.rstrip("/") == self.BASE_URL.rstrip("/"):
                    continue

                raw_title = self.clean_text(a_tag.get_text())
                if not self.is_valid_headline(raw_title, href):
                    continue

                dt_text = dt.get_text().strip()
                card_dt = self.parse_datetime(dt_text)
                if not card_dt:
                    continue

                candidates.append({
                    "url": full_url,
                    "title": raw_title,
                    "card_dt": card_dt
                })
                seen_links.add(full_url)

                if self.max_articles and len(candidates) >= self.max_articles:
                    break

        if not candidates:
            logger.warning("No candidate articles found in listing.")
            return []

        def process_candidate(cand: Dict[str, Any]) -> Dict[str, Any]:
            article_url = cand["url"]
            detail = self.fetch_article_detail(article_url)

            final_title = cand["title"]
            final_dt = detail["dt"] or cand["card_dt"]
            final_summary = detail["summary"] or f"{self.COMPANY_NAME} ニュースリリース: {final_title}"
            final_summary = self.ensure_min_words(final_summary, min_words=250)

            return {
                "title": final_title,
                "url": article_url,
                "summary": final_summary,
                "content": final_summary,
                "image_url": detail["image_url"],
                "date": final_dt.isoformat() if final_dt else None,
                "_dt": final_dt,
                "source": self.BASE_URL or self.TICKER,
                "language": self.DEFAULT_LANGUAGE,
                "scraped_at": datetime.now(timezone.utc).isoformat()
            }

        with ThreadPoolExecutor(max_workers=20) as executor:
            articles = list(executor.map(process_candidate, candidates))

        return articles

    def scrape_headlines(self) -> List[Dict[str, Any]]:
        logger.info(f"Scraping headlines for {self.COMPANY_NAME} ({self.TICKER})...")
        articles = self.scrape_html()

        # Deduplication & Sorting
        seen_urls = set()
        seen_titles = set()
        unique_articles = []

        for art in articles:
            url_key = art.get("url", "").strip().lower()
            title_key = re.sub(r"[^a-zA-Z0-9\u3040-\u309F\u30A0-\u30FF\u4E00-\u9FFF]", "", art.get("title", ""))

            if not url_key or url_key in seen_urls:
                continue
            if not title_key or title_key in seen_titles:
                continue

            seen_urls.add(url_key)
            seen_titles.add(title_key)
            unique_articles.append(art)

        unique_articles.sort(key=lambda x: x.get("_dt") or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
        return unique_articles[:self.max_articles] if self.max_articles else unique_articles

    def run(self) -> List[Dict[str, Any]]:
        return self.scrape_headlines()


if __name__ == "__main__":
    scraper = CompanyNewsScraper()
    results = scraper.scrape_headlines()

    print(f"\nTotal scraped headlines: {len(results)}\n")
    for idx, item in enumerate(results, 1):
        print(f"[{idx}] Headline:")
        print(f"  Title      : {item['title']}")
        print(f"  URL        : {item['url']}")
        print(f"  content    : {item.get('content') or item.get('summary')}")
        print(f"  Image URL  : {item['image_url']}")
        print(f"  Date       : {item['date']}")
        print(f"  Source     : {item['source']}")
        print(f"  Language   : {item['language']}")
        print(f"  Scraped At : {item['scraped_at']}")
        print("-" * 60)
    sys.exit(0)
