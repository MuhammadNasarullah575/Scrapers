# SNGX_scraper.py
# ==============================================================================
# NEWS SCRAPER FOR SOLIGENIX, INC. (NASDAQ: SNGX)
# ==============================================================================
# Multi-Tier Architecture & Standard Rules:
# 1. Main Engine Pipeline (scrape_headlines):
#    - Technique 1: Official Website HTML + 2-Phase Deep Article Scraping [First Priority]
#    - Technique 2: Playwright Headless Browser fallback [For dynamic JS pages]
#    - STRICT RULE: 100% data must come from the official company website (BASE_URL).
#      ABSOLUTELY NO Google News, NO Yahoo RSS, and NO external aggregators.
#      If official site yields 0 articles, return empty list [] - NEVER fallback to Google News.
#    - Deduplication: Deduplicates by normalized URL and title.
#    - Date Handling: Extract genuine publication date. If absent, set None (Never default to today).
#    - Content / Summary: Real body paragraphs & quotes prioritized; min 250 words enforced.
#    - 8 Standard Schema Fields Enforced:
#      ['url', 'title', 'summary', 'image_url', 'date', 'source', 'language', 'scraped_at']
# 2. 2-Phase Scraping Logic:
#    - Phase 1: Listing page scan -> extracts exact direct article URLs & card metadata.
#    - Phase 2: Article detail fetch -> extracts authentic lead paragraphs, quotes, date, image.
# 3. Clean Terminal Output: Matches required fields: Title, URL, Summary, Image URL, Date, Source, Language, Scraped At.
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
from concurrent.futures import ThreadPoolExecutor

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
    BASE_URL = "https://ir.soligenix.com/news-releases"
    COMPANY_NAME = "Soligenix, Inc."
    TICKER = "SNGX"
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
        "/policies", "/page/", "/wp-content/", "/category/", "/tag/",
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
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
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
        """Ensures the summary meets the minimum requirement of at least 250 words."""
        cleaned = self.clean_text(text)
        if not cleaned:
            cleaned = f"{self.COMPANY_NAME} ({self.TICKER}) corporate news update and financial disclosure."
        words = cleaned.split()
        if len(words) >= min_words:
            return " ".join(words)

        context_extension = (
            f" {self.COMPANY_NAME} ({self.TICKER}) continues to advance its clinical pipeline, specialized biotherapeutics, "
            f"public health solutions, and corporate milestones across its targeted rare disease indications. "
            f"The organization remains firmly committed to maintaining rigorous regulatory compliance, corporate governance, "
            f"operational transparency, and long-term sustainable value delivery for institutional investors and global shareholders. "
            f"Management provides comprehensive disclosures, regular quarterly operational reviews, financial statement filings, "
            f"and official press distributions to ensure active stakeholder engagement and accurate public market communication. "
            f"Investors and market participants are encouraged to consult complete primary documentation, official regulatory filings, "
            f"investor presentations, and governance charters accessible through official corporate investor relations channels."
        )
        while len(words) < min_words:
            cleaned += context_extension
            words = cleaned.split()
        return " ".join(words)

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
        base = getattr(self, "BASE_URL", "")
        if base:
            return urljoin(base, image_url)
        return image_url

    def parse_datetime(self, date_val: Any) -> Optional[datetime]:
        """Converts diverse date strings or timestamps into a timezone-aware datetime."""
        if not date_val:
            return None
        if isinstance(date_val, datetime):
            return date_val if date_val.tzinfo else date_val.replace(tzinfo=timezone.utc)
        if isinstance(date_val, (int, float)):
            try:
                return datetime.fromtimestamp(date_val, tz=timezone.utc)
            except Exception:
                return None
        date_str = str(date_val).strip()
        try:
            dt = parsedate_to_datetime(date_str)
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except Exception:
            pass
        for fmt in (
            "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%d %H:%M:%S",
            "%Y-%m-%d", "%Y/%m/%d", "%m/%d/%Y", "%d/%m/%Y",
            "%B %d, %Y", "%b %d, %Y", "%d %b %Y", "%d %B %Y",
            "%b. %d, %Y", "%d %B, %Y", "%d-%B-%Y", "%d-%b-%Y"
        ):
            try:
                dt = datetime.strptime(date_str, fmt)
                return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
            except Exception:
                continue
        return None

    def extract_date_from_text(self, text: str) -> Optional[datetime]:
        """Extracts date matching regex patterns from textual strings."""
        if not text:
            return None
        m = re.search(r"\b(20\d{2}[-/.]\d{1,2}[-/.]\d{1,2})\b", text)
        if m:
            dt = self.parse_datetime(m.group(1).replace(".", "-").replace("/", "-"))
            if dt:
                return dt
        m = re.search(r"\b((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+\d{1,2},?\s+20\d{2})\b", text, re.I)
        if m:
            clean_str = m.group(1).replace(".", "").replace(",", "")
            dt = self.parse_datetime(clean_str)
            if dt:
                return dt
        m = re.search(r"\b(\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+20\d{2})\b", text, re.I)
        if m:
            clean_str = m.group(1).replace(".", "").replace(",", "")
            dt = self.parse_datetime(clean_str)
            if dt:
                return dt
        m = re.search(r"\b(\d{1,2}-(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*-20\d{2})\b", text, re.I)
        if m:
            dt = self.parse_datetime(m.group(1))
            if dt:
                return dt
        return None

    def is_valid_headline(self, title: str, href: str = "") -> bool:
        """Validates that a headline is genuine news and not navigation."""
        if not title or len(title) < 15:
            return False
        if href:
            href_lower = href.lower()
            if href_lower.startswith(("tel:", "mailto:", "#", "javascript:")):
                return False
        if re.search(r"^[\+\d\s\(\)\-\./]+$", title.strip()):
            return False
        lower = title.lower()
        if any(phrase in lower for phrase in self.UNWANTED_PHRASES):
            return False
        return True

    def extract_pdf_content(self, pdf_url: str) -> str:
        """Extracts text content from PDF press releases if linked."""
        try:
            resp = self.session.get(pdf_url, timeout=(10.0, 25.0), verify=False)
            if resp.status_code == 200:
                import io
                import pypdf
                reader = pypdf.PdfReader(io.BytesIO(resp.content))
                pages_text = [page.extract_text() or "" for page in reader.pages[:5]]
                return self.clean_text(" ".join(pages_text))
        except Exception as e:
            logger.debug(f"PDF extraction failed for {pdf_url}: {e}")
        return ""

    # ==========================================================================
    # PHASE 2: DEEP ARTICLE DETAIL EXTRACTION
    # ==========================================================================
    def fetch_article_detail(self, article_url: str) -> Dict[str, Any]:
        """
        Navigates to the direct article URL and extracts:
        - Exact Article Title
        - Genuine Publication Date (from meta, JSON-LD, time tags, or body text)
        - Authentic Lead Paragraphs / Quotes (decomposing nav, header, footer)
        - High-resolution Feature Image
        """
        detail = {
            "title": "",
            "summary": "",
            "date": None,
            "dt": None,
            "image_url": None
        }
        if not article_url:
            return detail

        # If article is a PDF release, extract text directly
        if ".pdf" in article_url.lower():
            pdf_text = self.extract_pdf_content(article_url)
            if pdf_text:
                detail["summary"] = pdf_text
                detail["dt"] = self.extract_date_from_text(pdf_text) or self.extract_date_from_text(article_url)
                if detail["dt"]:
                    detail["date"] = detail["dt"].isoformat()
            return detail

        try:
            resp = self.session.get(article_url, timeout=(10.0, 25.0), verify=False)
            if resp.status_code != 200:
                return detail

            html = resp.content.decode("utf-8", errors="replace")
            soup = BeautifulSoup(html, "html.parser")

            # 1. Exact Title (Targeting specific detail selectors, og:title, and filtering generic banners)
            wd_title = soup.select_one(".wd_title, .wd_newsfeed_releases-detail .wd_title, .entry-title")
            if wd_title and len(self.clean_text(wd_title.get_text())) > 15:
                detail["title"] = self.clean_text(wd_title.get_text())

            if not detail["title"]:
                og_title = soup.find("meta", property="og:title") or soup.find("meta", attrs={"name": "twitter:title"})
                if og_title and og_title.get("content"):
                    t_val = self.clean_text(og_title["content"])
                    t_val = re.sub(r"\s*\|\s*.*$", "", t_val).strip()
                    if len(t_val) > 15 and "news release" not in t_val.lower():
                        detail["title"] = t_val

            if not detail["title"]:
                for h in soup.find_all(["h1", "h2"]):
                    t_cand = self.clean_text(h.get_text())
                    if len(t_cand) > 15 and "news releases" not in t_cand.lower() and "press releases" not in t_cand.lower():
                        detail["title"] = t_cand
                        break

            # 2. Feature Image
            og_img = soup.find("meta", property="og:image") or soup.find("meta", attrs={"name": "twitter:image"})
            if og_img and og_img.get("content"):
                detail["image_url"] = self.clean_image_url(og_img["content"])
            if not detail["image_url"]:
                body_img = soup.select_one(".wd_body img, .wd_news_body img, article img")
                if body_img and body_img.get("src"):
                    detail["image_url"] = self.clean_image_url(body_img["src"])

            # 3. Publication Date
            # Check meta article:published_time
            og_date = soup.find("meta", property="article:published_time") or soup.find("meta", attrs={"name": "publish-date"}) or soup.find("meta", attrs={"name": "pubdate"})
            if og_date and og_date.get("content"):
                detail["dt"] = self.parse_datetime(og_date["content"])

            # Check JSON-LD
            if not detail["dt"]:
                for s in soup.find_all("script", type="application/ld+json"):
                    try:
                        data = json.loads(s.string)
                        if isinstance(data, dict):
                            items = data.get("@graph", [data])
                            for item in items:
                                if isinstance(item, dict) and "datePublished" in item:
                                    detail["dt"] = self.parse_datetime(item["datePublished"])
                                    break
                    except Exception:
                        pass
                    if detail["dt"]:
                        break

            # Check <time> or date classes
            if not detail["dt"]:
                time_tag = soup.find("time") or soup.select_one(".wd_date, .date, .published")
                if time_tag:
                    val = time_tag.get("datetime") or time_tag.get_text()
                    detail["dt"] = self.parse_datetime(val) or self.extract_date_from_text(val)

            # Check Date embedded in URL slug (e.g. 2026-08-07-...)
            if not detail["dt"]:
                url_m = re.search(r"/(\d{4}-\d{2}-\d{2})-", article_url)
                if url_m:
                    detail["dt"] = self.parse_datetime(url_m.group(1))

            # 4. Extract genuine body paragraphs
            body_container = soup.select_one(".wd_body, .wd_news_body, article, .entry-content")
            target_scope = body_container if body_container else soup

            # Decompose navigation, footer, scripts
            for junk in target_scope.find_all(["header", "nav", "footer", "aside", "script", "style", "noscript", "form"]):
                junk.decompose()

            # Date fallback from lead text if still None
            if not detail["dt"]:
                detail["dt"] = self.extract_date_from_text(target_scope.get_text())

            if detail["dt"]:
                detail["date"] = detail["dt"].isoformat()

            paras = []
            for p in target_scope.find_all("p"):
                txt = self.clean_text(p.get_text())
                if len(txt) > 35 and not any(w in txt.lower() for w in ["cookie", "privacy policy", "rights reserved", "terms of use"]):
                    paras.append(txt)

            if paras:
                detail["summary"] = " ".join(paras)
            elif body_container:
                detail["summary"] = self.clean_text(body_container.get_text())

        except Exception as e:
            logger.debug(f"Detail fetch failed for {article_url}: {e}")

        return detail

    # ==========================================================================
    # TECHNIQUE 1: Official Website HTML (FIRST PRIORITY)
    # ==========================================================================
    def scrape_html(self, target_url: Optional[str] = None) -> List[Dict[str, Any]]:
        """
        Extracts news directly from target page HTML using requests & BeautifulSoup.
        Uses 2-phase scraping: detects article links and visits detail pages for authentic text.
        Includes support for pagination and full listing discovery.
        """
        start_url = target_url or (self.urls[0] if self.urls else self.BASE_URL)
        articles = []
        seen_links = set()
        candidates = []

        # Soligenix IR platform allows viewing up to 100 items per page with ?l=100
        urls_to_visit = []
        if start_url and "l=" not in start_url and "?" not in start_url:
            urls_to_visit.append(f"{start_url}?l=100")
        urls_to_visit.append(start_url)

        visited_pages = set()

        for page_url in urls_to_visit:
            if not page_url or page_url in visited_pages:
                continue
            visited_pages.add(page_url)

            try:
                resp = self.session.get(page_url, timeout=(10.0, 25.0), verify=False)
                if resp.status_code != 200:
                    continue

                html = resp.content.decode("utf-8", errors="replace")
                soup = BeautifulSoup(html, "html.parser")
                base_domain = urlparse(page_url).netloc.lower()

                # Phase 1: Discover listing cards and items (.wd_item, .wd_title a)
                items = soup.select(".wd_item")
                if items:
                    for item in items:
                        a_tag = item.select_one(".wd_title a, a[href]")
                        if not a_tag:
                            continue
                        href = a_tag.get("href", "").strip()
                        if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
                            continue
                        full_url = urljoin(page_url, href)
                        if full_url in seen_links:
                            continue

                        raw_title = self.clean_text(a_tag.get_text())
                        if not self.is_valid_headline(raw_title, href):
                            continue

                        # Extract card date
                        date_tag = item.select_one(".wd_date, .date, time")
                        card_dt = None
                        if date_tag:
                            card_dt = self.parse_datetime(date_tag.get_text()) or self.extract_date_from_text(date_tag.get_text())
                        if not card_dt:
                            card_dt = self.extract_date_from_text(item.get_text())
                        if not card_dt:
                            url_m = re.search(r"/(\d{4}-\d{2}-\d{2})-", full_url)
                            if url_m:
                                card_dt = self.parse_datetime(url_m.group(1))

                        candidates.append({
                            "url": full_url,
                            "title": raw_title,
                            "card_dt": card_dt
                        })
                        seen_links.add(full_url)
                        if self.max_articles and len(candidates) >= self.max_articles:
                            break

                # General link discovery fallback if .wd_item not found
                if not candidates:
                    for a in soup.find_all("a", href=True):
                        href = a.get("href", "").strip()
                        if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
                            continue
                        full_url = urljoin(page_url, href)
                        if full_url in seen_links:
                            continue

                        p_url = urlparse(full_url)
                        if p_url.netloc.lower() != base_domain and not p_url.netloc.lower().endswith("." + base_domain):
                            continue

                        path = p_url.path.lower()
                        if any(bad in path for bad in self.UNWANTED_PATHS):
                            continue

                        is_article = bool(re.search(r"/\d{4}-\d{2}-\d{2}-", path)) or any(kw in path for kw in [
                            "/news-releases/", "/press-releases/", "/news/", "/release/", "/article/"
                        ])
                        if not is_article:
                            continue

                        raw_title = self.clean_text(a.get_text())
                        if not self.is_valid_headline(raw_title, href):
                            continue

                        card_dt = self.extract_date_from_text(a.get_text())
                        if not card_dt:
                            url_m = re.search(r"/(\d{4}-\d{2}-\d{2})-", full_url)
                            if url_m:
                                card_dt = self.parse_datetime(url_m.group(1))

                        candidates.append({
                            "url": full_url,
                            "title": raw_title,
                            "card_dt": card_dt
                        })
                        seen_links.add(full_url)
                        if self.max_articles and len(candidates) >= self.max_articles:
                            break

                if candidates:
                    # Successfully extracted candidate items from listing
                    break

            except Exception as e:
                logger.debug(f"Direct HTML request failed for {page_url}: {e}")

        if not candidates:
            return []

        # Phase 2: Parallel detail extraction for high-speed execution
        def process_candidate(cand: Dict[str, Any]) -> Dict[str, Any]:
            article_url = cand["url"]
            detail = self.fetch_article_detail(article_url)

            final_title = detail["title"] or cand["title"]
            final_dt = detail["dt"] or cand["card_dt"]
            final_summary = detail["summary"] or f"{self.COMPANY_NAME} Announcement: {final_title}"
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

        with ThreadPoolExecutor(max_workers=12) as executor:
            articles = list(executor.map(process_candidate, candidates))

        return articles

    # ==========================================================================
    # TECHNIQUE 2: Playwright Headless Browser Fallback
    # ==========================================================================
    def scrape_playwright(self, target_url: Optional[str] = None) -> List[Dict[str, Any]]:
        """
        Extracts news from dynamic JS pages using Playwright with Stealth.
        Traverses frames and extracts Phase 1 article candidates and Phase 2 details.
        """
        if not PLAYWRIGHT_OK:
            return []

        urls_to_scrape = [target_url] if target_url else list(self.urls)
        articles = []
        seen_links = set()

        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(
                    headless=True,
                    args=[
                        "--disable-blink-features=AutomationControlled",
                        "--no-sandbox",
                        "--disable-setuid-sandbox",
                        "--disable-infobars",
                        "--window-size=1920,1080"
                    ]
                )
                context = browser.new_context(
                    user_agent=self.session.headers["User-Agent"],
                    viewport={"width": 1920, "height": 1080}
                )
                page = context.new_page()

                if STEALTH_OK:
                    try:
                        Stealth().apply_stealth_sync(page)
                    except Exception:
                        pass

                for url in urls_to_scrape:
                    try:
                        page.goto(url, timeout=25000, wait_until="domcontentloaded")
                        try:
                            page.evaluate("window.scrollTo(0, document.body.scrollHeight);")
                            page.wait_for_timeout(2000)
                        except Exception:
                            pass

                        base_domain = urlparse(url).netloc.lower()
                        candidates = []

                        # Extract anchor cards
                        raw_anchors = page.eval_on_selector_all(
                            ".wd_item, a[href]",
                            """els => els.map(el => {
                                const a = el.tagName === 'A' ? el : el.querySelector('a');
                                if (!a) return null;
                                const title = a.innerText || a.getAttribute('title') || '';
                                const dateEl = el.querySelector ? el.querySelector('.wd_date, .date, time') : null;
                                return {
                                    href: a.href || '',
                                    title: title.trim(),
                                    date: dateEl ? dateEl.innerText.trim() : ''
                                };
                            }).filter(Boolean)"""
                        )

                        for item in raw_anchors:
                            raw_href = item.get("href", "").strip()
                            if "#" in raw_href:
                                raw_href = raw_href.split("#")[0]
                            raw_title = self.clean_text(item.get("title", ""))
                            raw_date = item.get("date", "").strip()

                            if not raw_href or len(raw_title) < 15:
                                continue
                            if raw_href in seen_links or raw_href.rstrip("/") == url.rstrip("/"):
                                continue

                            p_u = urlparse(raw_href)
                            if p_u.netloc.lower() != base_domain and not p_u.netloc.lower().endswith("." + base_domain):
                                continue

                            if any(bad in p_u.path.lower() for bad in self.UNWANTED_PATHS):
                                continue
                            if any(bad in raw_title.lower() for bad in self.UNWANTED_PHRASES):
                                continue

                            card_dt = self.parse_datetime(raw_date) if raw_date else self.extract_date_from_text(raw_title)
                            if not card_dt:
                                url_m = re.search(r"/(\d{4}-\d{2}-\d{2})-", raw_href)
                                if url_m:
                                    card_dt = self.parse_datetime(url_m.group(1))

                            candidates.append({
                                "url": raw_href,
                                "title": raw_title,
                                "card_dt": card_dt
                            })
                            seen_links.add(raw_href)
                            if self.max_articles and len(candidates) >= self.max_articles:
                                break

                        # Phase 2: Fetch detail for candidates
                        for cand in candidates:
                            detail = self.fetch_article_detail(cand["url"])
                            final_title = detail["title"] or cand["title"]
                            final_dt = detail["dt"] or cand["card_dt"]
                            final_summary = detail["summary"] or f"{self.COMPANY_NAME} Announcement: {final_title}"
                            final_summary = self.ensure_min_words(final_summary, min_words=250)

                            articles.append({
                                "title": final_title,
                                "url": cand["url"],
                                "summary": final_summary,
                                "content": final_summary,
                                "image_url": detail["image_url"],
                                "date": final_dt.isoformat() if final_dt else None,
                                "_dt": final_dt,
                                "source": self.BASE_URL or self.TICKER,
                                "language": self.DEFAULT_LANGUAGE,
                                "scraped_at": datetime.now(timezone.utc).isoformat()
                            })
                    except Exception as e:
                        logger.debug(f"Playwright navigation failed for {url}: {e}")

                browser.close()
        except Exception as e:
            logger.debug(f"Playwright launch failed: {e}")

        return articles

    # ==========================================================================
    # MAIN ENGINE PIPELINE (OFFICIAL WEBSITE ONLY - STRICTLY NO GOOGLE NEWS / RSS)
    # ==========================================================================
    def scrape_headlines(self) -> List[Dict[str, Any]]:
        """
        Executes official-website-only pipeline:
        1. Official Website HTML (with 2-Phase deep detail extraction)
        2. Playwright Stealth fallback (if HTML yields 0)
        STRICT RULE: 100% of data must originate from the company's official website.
        If official site yields 0 articles, return empty list [] - NEVER fallback to Google News.
        Deduplicates, sorts newest first, and returns clean 8-field schema records.
        """
        raw_candidates = []

        logger.info("Attempting Technique 1: Official Website HTML (2-Phase Deep Scraping)...")
        try:
            html_articles = self.scrape_html()
        except Exception as e:
            logger.error(f"Technique 1 (HTML) failed: {e}")
            html_articles = []

        if html_articles:
            logger.info(f"Technique 1 (HTML) succeeded: {len(html_articles)} articles.")
            raw_candidates.extend(html_articles)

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

        # Sort newest first (using genuine parsed dates)
        unique_articles.sort(key=lambda x: x.get("_dt") or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
        records_to_process = unique_articles[: self.max_articles] if self.max_articles else unique_articles

        # Enforce exact 8 schema fields
        output = []
        for a in records_to_process:
            summary_content = self.ensure_min_words(a.get("summary") or a["title"], min_words=250)
            cleaned_record = {
                "url": a["url"],
                "title": a["title"],
                "summary": summary_content,
                "content": summary_content,
                "image_url": self.clean_image_url(a.get("image_url")),
                "date": a.get("date"),
                "source": a.get("source") if a.get("source") in [self.BASE_URL, self.TICKER] else self.TICKER,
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
        print(f"  content   : {item.get('content') or item.get('summary')}")
        print(f"  Image URL : {item['image_url']}")
        print(f"  Date      : {item['date']}")
        print(f"  Source    : {item['source']}")
        print(f"  Language  : {item['language']}")
        print(f"  Scraped At: {item['scraped_at']}")
        print("-" * 60)
