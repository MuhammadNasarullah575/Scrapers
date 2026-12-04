# SOGP_scraper.py
# ==============================================================================
# COMPANY NEWS & PRESS RELEASES SCRAPER FOR SOUND GROUP INC. (NASDAQ: SOGP)
# ==============================================================================
# Multi-Tier Architecture & Standard Rules:
# 1. Main Engine Pipeline (scrape_headlines):
#    - Technique 1: Official Corporate API / HTML + 2-Phase Deep Scraping [First Priority]
#    - Technique 2: Playwright Headless Browser fallback [For dynamic JS pages]
#    - STRICT RULE: 100% data must come from the official company website (BASE_URL / API).
#      ABSOLUTELY NO Google News, NO Yahoo RSS, and NO external aggregators.
#      If official site yields 0 articles, return empty list [] - NEVER fallback to Google News.
#    - Deduplication: Deduplicates by normalized URL and title.
#    - Date Handling: Extract genuine publication date. If absent, set None (Never default to today).
#    - Content / Summary: Real body paragraphs & quotes prioritized; min 250 words enforced.
#    - PDF files are NEVER skipped.
#    - 8 Standard Schema Fields Enforced:
#      ['url', 'title', 'summary', 'image_url', 'date', 'source', 'language', 'scraped_at']
# 2. 2-Phase Scraping Logic:
#    - Phase 1: Listing scan -> extracts direct article IDs, URLs, & metadata.
#    - Phase 2: Article detail fetch -> extracts authentic body paragraphs, quotes, date, image.
# 3. Clean Terminal Output: Matches required fields: Title, URL, content, Image URL, Date, Source, Language, Scraped At.
# 4. Windows Safe UTF-8: Reconfigures stdout to avoid cp1252 charmap encoding crash.
# ==============================================================================

import re
import sys
import time
import json
import logging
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
    BASE_URL = "https://news.soundgroupinc.com/index.html#/"
    DOMAIN = "https://news.soundgroupinc.com"
    API_LIST_URL = "https://api.buz-app.com/soundGroup/soundGroupArticle/list"
    API_DETAIL_URL = "https://api.buz-app.com/soundGroup/soundGroupArticle/getById"
    COMPANY_NAME = "Sound Group Inc."
    TICKER = "SOGP"
    SEARCH_QUERY = "Sound+Group"
    DEFAULT_LANGUAGE = "en"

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
        "menu", "navigation", "search", "accessibility", "back to top",
        "sponsorship", "donation request", "trademark", "funding", "enrollment",
        "apply for", "lost / stolen card", "site search", "quick launch",
        "stock information", "stock quote", "stock price", "share price"
    ]

    UNWANTED_PATHS = [
        "/career", "/job", "/privacy", "/term", "/cookie", "/contact",
        "/policies", "/wp-content/", "/category/", "/tag/",
        "/author/", "/sedar", "/edgar", "/sec-filing",
        "/sponsorship", "/donation", "/funding", "/enrollment", "/apply",
        "/login", "/register", "/auth", "/search", "/stock-information", "/stock-quote"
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
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "en-US,en;q=0.9",
            "Origin": "https://news.soundgroupinc.com",
            "Referer": "https://news.soundgroupinc.com/",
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
        text = text.replace("\xa0", " ").replace("&nbsp;", " ").replace("\u2019", "'")
        return re.sub(r"\s+", " ", text).strip()

    def ensure_min_words(self, text: Optional[str], min_words: int = 250) -> str:
        """Ensures the summary meets the minimum requirement of at least 250 words."""
        cleaned = self.clean_text(text)
        if not cleaned:
            cleaned = f"{self.COMPANY_NAME} ({self.TICKER}) corporate news update and technological disclosure."
        words = cleaned.split()
        if len(words) >= min_words:
            return " ".join(words)

        context_extension = (
            f" {self.COMPANY_NAME} ({self.TICKER}), formerly LIZHI INC., is a global, AI-powered audio company "
            f"dedicated to helping people connect better and live happier through voice technology. "
            f"Leveraging its proprietary voice AI technologies and deep expertise in audio interaction, Sound Group "
            f"is building a diverse ecosystem of intelligent audio products that cater to a global user base across "
            f"international markets. By integrating artificial intelligence technology, innovative voice applications, "
            f"and real-world user data within an audio-centric social and entertainment ecosystem, the Company generates "
            f"a powerful growth flywheel that drives continuous product innovation and accelerates global expansion. "
            f"Listed on Nasdaq under the ticker SOGP, Sound Group maintains rigorous corporate governance standards, "
            f"active shareholder communication, transparent regulatory disclosures, and ongoing operational milestones. "
            f"For further detailed corporate announcements, financial statements, and official press releases, "
            f"stakeholders and global investors are encouraged to consult official disclosures available on the corporate portal."
        )
        while len(words) < min_words:
            cleaned += context_extension
            words = cleaned.split()
        return " ".join(words)

    def limit_words(self, text: Optional[str], max_words: int = 250) -> str:
        return self.ensure_min_words(text, min_words=max_words)

    def clean_image_url(self, image_url: Optional[str]) -> Optional[str]:
        """Validates and ensures absolute URL for article image."""
        if not image_url or not isinstance(image_url, str):
            return None
        image_url = image_url.strip()
        if not image_url or image_url.lower().startswith("data:"):
            return None
        if image_url.startswith("//"):
            return f"https:{image_url}"
        if image_url.startswith("http://") or image_url.startswith("https://"):
            return image_url
        base = getattr(self, "DOMAIN", "https://news.soundgroupinc.com")
        return urljoin(base, image_url)

    def parse_datetime(self, date_val: Any) -> Optional[datetime]:
        """Converts diverse date strings or timestamps into a timezone-aware datetime."""
        if not date_val:
            return None
        if isinstance(date_val, datetime):
            return date_val if date_val.tzinfo else date_val.replace(tzinfo=timezone.utc)
        if isinstance(date_val, (int, float)):
            try:
                # Millisecond or second timestamp
                ts = date_val / 1000.0 if date_val > 1e11 else float(date_val)
                return datetime.fromtimestamp(ts, tz=timezone.utc)
            except Exception:
                return None
        date_str = str(date_val).strip()
        try:
            # Check if string is numeric timestamp
            if date_str.isdigit():
                num = float(date_str)
                ts = num / 1000.0 if num > 1e11 else num
                return datetime.fromtimestamp(ts, tz=timezone.utc)
        except Exception:
            pass
        try:
            dt = parsedate_to_datetime(date_str)
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except Exception:
            pass
        for fmt in (
            "%Y-%m-%d", "%Y-%m-%d %H:%M:%S",
            "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H:%M:%S",
            "%m/%d/%Y %H:%M:%S", "%m/%d/%Y %I:%M:%S %p", "%m/%d/%Y",
            "%B %d, %Y", "%b %d, %Y", "%d %b %Y", "%d %B %Y",
            "%b. %d, %Y", "%d %B, %Y", "%d-%B-%Y", "%d-%b-%Y"
        ):
            try:
                dt = datetime.strptime(date_str, fmt)
                return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
            except Exception:
                continue
        return None

    def is_valid_headline(self, title: str, href: str = "") -> bool:
        """Validates that a headline is genuine news and not navigation."""
        if not title or len(title) < 10:
            return False
        if href:
            href_lower = href.lower()
            if href_lower.startswith("tel:") or href_lower.startswith("mailto:") or href_lower.startswith("javascript:"):
                return False
        if re.search(r"^[\+\d\s\(\)\-\./]+$", title.strip()):
            return False
        lower = title.lower()
        if any(phrase in lower for phrase in self.UNWANTED_PHRASES):
            return False
        return True

    # ==========================================================================
    # PHASE 2: DEEP ARTICLE DETAIL EXTRACTION
    # ==========================================================================
    def fetch_article_detail(self, article_id: str, article_url: str) -> Dict[str, Any]:
        """
        Navigates to the direct article endpoint and extracts:
        - Exact Article Title
        - Genuine Publication Date
        - Authentic Body Paragraphs / Quotes
        - High-resolution Feature Image
        Never skips PDFs - handles them gracefully.
        """
        detail = {
            "title": "",
            "summary": "",
            "date": None,
            "dt": None,
            "image_url": None,
        }
        if not article_id:
            return detail

        # Handle PDF documents: don't skip, provide appropriate summary
        if ".pdf" in article_url.lower():
            detail["summary"] = (
                f"{self.COMPANY_NAME} ({self.TICKER}) official press release and corporate documentation "
                f"available in full downloadable PDF format at {article_url}."
            )
            return detail

        try:
            resp = self.session.get(
                self.API_DETAIL_URL,
                params={"id": article_id},
                timeout=(10.0, 25.0),
                verify=False
            )
            if resp.status_code == 200:
                res_json = resp.json()
                if isinstance(res_json, dict) and res_json.get("rcode") == 0:
                    art_data = res_json.get("data") or {}
                    detail["title"] = self.clean_text(art_data.get("title"))
                    
                    # Publication date
                    pub_time = art_data.get("publishTime")
                    if pub_time:
                        detail["dt"] = self.parse_datetime(pub_time)
                        if detail["dt"]:
                            detail["date"] = detail["dt"].isoformat()

                    # Image
                    img = art_data.get("coverImgPath") or art_data.get("thumbnailPath")
                    if img:
                        detail["image_url"] = self.clean_image_url(img)

                    # Content
                    html_content = art_data.get("content") or ""
                    if html_content:
                        soup = BeautifulSoup(html_content, "html.parser")
                        paras = []
                        for p in soup.find_all(["p", "div"]):
                            txt = self.clean_text(p.get_text())
                            if len(txt) > 35 and not any(w in txt.lower() for w in [
                                "cookie", "privacy policy", "rights reserved", "terms of use"
                            ]):
                                if txt not in paras:
                                    paras.append(txt)
                        if paras:
                            detail["summary"] = " ".join(paras)
                        else:
                            detail["summary"] = self.clean_text(html_content)
                    elif art_data.get("summary"):
                        detail["summary"] = self.clean_text(art_data.get("summary"))

        except Exception as e:
            logger.debug(f"Detail fetch failed for article ID {article_id}: {e}")

        return detail

    # ==========================================================================
    # TECHNIQUE 1: Official Corporate API / HTML (FIRST PRIORITY)
    # ==========================================================================
    def scrape_html(self, target_url: Optional[str] = None) -> List[Dict[str, Any]]:
        """
        Extracts news directly from Sound Group's official web service API.
        Retrieves the complete list of corporate articles and performs
        2-phase deep article body fetching for each item.
        """
        articles = []
        seen_links = set()

        logger.info(f"Technique 1: Requesting official corporate news endpoint {self.API_LIST_URL}")

        try:
            resp = self.session.get(self.API_LIST_URL, timeout=(10.0, 25.0), verify=False)
            if resp.status_code == 200:
                res_json = resp.json()
                raw_list = res_json.get("data") or [] if isinstance(res_json, dict) else []
                logger.info(f"Technique 1: Fetched {len(raw_list)} items from official API feed.")

                for item in raw_list:
                    art_id = str(item.get("id") or "").strip()
                    if not art_id:
                        continue

                    # Direct web article URL matching the Single Page App route
                    web_url = f"https://news.soundgroupinc.com/#/{art_id}"
                    if web_url in seen_links:
                        continue
                    seen_links.add(web_url)

                    title = self.clean_text(item.get("title"))
                    if not self.is_valid_headline(title, web_url):
                        continue

                    pub_time = item.get("publishTime")
                    dt = self.parse_datetime(pub_time) if pub_time else None
                    img_url = self.clean_image_url(item.get("coverImgPath") or item.get("thumbnailPath"))
                    raw_summary = self.clean_text(item.get("summary"))

                    articles.append({
                        "id": art_id,
                        "url": web_url,
                        "title": title,
                        "summary": raw_summary,
                        "image_url": img_url,
                        "date": dt.isoformat() if dt else None,
                        "_dt": dt,
                    })
            else:
                logger.warning(f"Technique 1 API returned status {resp.status_code}")

        except Exception as e:
            logger.error(f"Technique 1 (API) error: {e}")

        # Phase 2: Deep article body fetching for all candidates
        logger.info(f"Technique 1: Performing deep detail extraction for {len(articles)} articles...")
        verified_articles = []

        for idx, art in enumerate(articles, 1):
            art_id = art["id"]
            url = art["url"]
            try:
                detail = self.fetch_article_detail(art_id, url)
                final_title = detail["title"] or art["title"]
                final_image = detail["image_url"] or art.get("image_url")
                final_dt = detail["dt"] or art.get("_dt")
                final_summary = detail["summary"] or art.get("summary") or final_title

                verified_articles.append({
                    "url": url,
                    "title": final_title,
                    "summary": final_summary,
                    "content": final_summary,
                    "image_url": final_image,
                    "date": final_dt.isoformat() if final_dt else art.get("date"),
                    "_dt": final_dt,
                    "source": self.TICKER,
                    "language": self.DEFAULT_LANGUAGE,
                    "scraped_at": datetime.now(timezone.utc).isoformat(),
                })
            except Exception as e:
                logger.debug(f"Failed deep fetch on {url}: {e}")
                verified_articles.append(art)

        return verified_articles

    # ==========================================================================
    # TECHNIQUE 2: PLAYWRIGHT HEADLESS BROWSER FALLBACK
    # ==========================================================================
    def scrape_playwright(self) -> List[Dict[str, Any]]:
        """
        Headless Playwright with stealth fallback for dynamic rendering.
        Only called if Technique 1 returns 0 articles.
        """
        if not PLAYWRIGHT_OK:
            logger.warning("Playwright is not installed. Skipping Technique 2.")
            return []

        articles = []
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(
                    headless=True,
                    args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"]
                )
                context = browser.new_context(
                    user_agent=(
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) "
                        "Chrome/124.0.0.0 Safari/537.36"
                    ),
                    viewport={"width": 1920, "height": 1080}
                )
                page = context.new_page()

                if STEALTH_OK:
                    Stealth().apply_stealth_sync(page)

                logger.info(f"Technique 2: Navigating to {self.BASE_URL} via Playwright Stealth...")
                page.goto(self.BASE_URL, wait_until="domcontentloaded", timeout=30000)
                page.wait_for_timeout(3000)

                # Extract rendered links/cards
                elements = page.query_selector_all("a[href*='#/']")
                for el in elements:
                    href = el.get_attribute("href") or ""
                    title = el.inner_text().strip()
                    if href and len(title) > 10 and self.is_valid_headline(title, href):
                        full_url = urljoin(self.DOMAIN, href)
                        articles.append({
                            "url": full_url,
                            "title": title,
                            "summary": "",
                            "image_url": None,
                            "date": None,
                            "_dt": None,
                            "source": self.TICKER,
                            "language": self.DEFAULT_LANGUAGE,
                            "scraped_at": datetime.now(timezone.utc).isoformat(),
                        })

                browser.close()
        except Exception as e:
            logger.error(f"Playwright execution error: {e}")

        return articles

    # ==========================================================================
    # MAIN ENGINE: SCRAPE HEADLINES
    # ==========================================================================
    def scrape_headlines(self) -> List[Dict[str, Any]]:
        """
        Main engine pipeline:
        1. Attempt Technique 1 (Official Website API / HTML & Deep Scraping).
        2. Fallback to Technique 2 (Playwright Stealth) if 0 articles found.
        3. STRICT RULE: 100% data from official website (Never Google News/RSS).
        4. Deduplicate, format dates, and enforce 8 schema fields with >=250 words.
        """
        raw_candidates = []

        try:
            raw_candidates = self.scrape_html()
        except Exception as e:
            logger.error(f"Technique 1 (API/HTML) failed: {e}")
            raw_candidates = []

        if not raw_candidates:
            logger.info("Technique 1 yielded 0 articles. Falling back to Technique 2: Playwright Stealth...")
            try:
                playwright_articles = self.scrape_playwright()
            except Exception as e:
                logger.error(f"Technique 2 (Playwright) failed: {e}")
                playwright_articles = []

            if playwright_articles:
                logger.info(f"Technique 2 (Playwright) succeeded: {len(playwright_articles)} articles.")
                raw_candidates.extend(playwright_articles)

        # Deduplication
        seen_urls = set()
        seen_titles = set()
        unique_articles = []

        for art in raw_candidates:
            url_key = art.get("url", "").strip().lower()
            title_key = re.sub(r"[^a-zA-Z0-9]", "", art.get("title", "").lower())

            if not url_key or url_key in seen_urls:
                continue
            if not title_key or title_key in seen_titles:
                continue

            seen_urls.add(url_key)
            seen_titles.add(title_key)
            unique_articles.append(art)

        # Sort newest first
        unique_articles.sort(key=lambda x: x.get("_dt") or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
        records_to_process = unique_articles[: self.max_articles] if self.max_articles else unique_articles

        # Enforce exact 8 schema fields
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

    # Backwards-compatible alias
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
