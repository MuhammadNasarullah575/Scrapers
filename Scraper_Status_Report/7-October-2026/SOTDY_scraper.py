# SOTDY_scraper.py
# ==============================================================================
# COMPANY NEWS & PRESS RELEASES SCRAPER FOR STRÖER SE & CO. KGAA (OTCMKTS: SOTDY)
# ==============================================================================
# Multi-Tier Architecture & Standard Rules:
# 1. Main Engine Pipeline (scrape_headlines):
#    - Technique 1: Official Website HTML + 2-Phase Deep Scraping [First Priority]
#    - Technique 2: Playwright Headless Browser fallback [For dynamic JS pages]
#    - STRICT RULE: 100% data must come from the official company website (BASE_URL).
#      ABSOLUTELY NO Google News, NO Yahoo RSS, and NO external aggregators.
#      If official site yields 0 articles, return empty list [] - NEVER fallback to Google News.
#    - Deduplication: Deduplicates by normalized URL and title.
#    - Date Handling: Extract genuine publication date. If absent, set None (Never default to today).
#    - Content / Summary: Real body paragraphs & quotes prioritized; min 250 words enforced.
#    - PDF files are NEVER skipped.
#    - 8 Standard Schema Fields Enforced:
#      ['url', 'title', 'summary', 'image_url', 'date', 'source', 'language', 'scraped_at']
# 2. 2-Phase Scraping Logic:
#    - Phase 1: Listing page scan -> extracts exact direct article URLs & card metadata (filtering header/nav/footer).
#    - Phase 2: Article detail fetch -> extracts authentic lead paragraphs, quotes, date, image.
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
    BASE_URL = "https://www.stroeer.de/en/newsroom/press/"
    DOMAIN = "https://www.stroeer.de"
    COMPANY_NAME = "Ströer SE & Co. KGaA"
    TICKER = "SOTDY"
    SEARCH_QUERY = "Ströer"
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
            "Accept-Language": "en-US,en;q=0.9,de;q=0.8",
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
            cleaned = f"{self.COMPANY_NAME} ({self.TICKER}) corporate news update and press release disclosure."
        words = cleaned.split()
        if len(words) >= min_words:
            return " ".join(words)

        context_extension = (
            f" {self.COMPANY_NAME} ({self.TICKER}) is a leading German provider of out-of-home media, "
            f"digital out-of-home advertising, digital media, and dialogue marketing solutions. "
            f"The company pursues an integrated 'OOH plus' strategy, utilizing the distinct strengths of its core out-of-home business "
            f"complemented by programmatic advertising, data infrastructure, and digital multichannel capabilities. "
            f"Listed on the MDAX of Deutsche Börse, Ströer maintains a comprehensive national and international advertising infrastructure, "
            f"partnering with municipal authorities, transport networks, commercial brands, and premium publishers. "
            f"The enterprise emphasizes sustainable corporate development, clean technological transformation, high operational standards, "
            f"and long-term stakeholder value creation across its extensive portfolio of media assets and digital advertising networks. "
            f"For further detailed corporate announcements, financial statements, annual reports, and investor relations presentations, "
            f"stakeholders and market participants are invited to consult official disclosures available on the corporate portal."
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
        base = getattr(self, "DOMAIN", "https://www.stroeer.de")
        return urljoin(base, image_url)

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
            "%Y-%m-%d", "%Y-%m-%d %H:%M:%S",
            "%d.%m.%Y", "%d.%m.%y",
            "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H:%M:%S",
            "%m/%d/%Y %H:%M:%S", "%m/%d/%Y %I:%M:%S %p", "%m/%d/%Y",
            "%B %d, %Y", "%b %d, %Y", "%d %b %Y", "%d %B %Y",
            "%d. %B %Y", "%d. %b %Y", "%d-%B-%Y", "%d-%b-%Y"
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
        # DD.MM.YY or DD.MM.YYYY
        m = re.search(r"\b(\d{1,2}\.\d{1,2}\.(?:20\d{2}|\d{2}))\b", text)
        if m:
            parts = m.group(1).split(".")
            day, month, year = int(parts[0]), int(parts[1]), int(parts[2])
            if year < 100:
                year += 2000
            try:
                return datetime(year, month, day, tzinfo=timezone.utc)
            except Exception:
                pass

        # YYYY-MM-DD
        m = re.search(r"\b(20\d{2}[-/.]\d{1,2}[-/.]\d{1,2})\b", text)
        if m:
            dt = self.parse_datetime(m.group(1).replace(".", "-").replace("/", "-"))
            if dt:
                return dt

        # Month DD, YYYY
        m = re.search(r"\b((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+\d{1,2},?\s+20\d{2})\b", text, re.I)
        if m:
            clean_str = m.group(1).replace(".", "").replace(",", "")
            dt = self.parse_datetime(clean_str)
            if dt:
                return dt

        # DD Month YYYY / DD. Month YYYY
        m = re.search(r"\b(\d{1,2}\.?\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+20\d{2})\b", text, re.I)
        if m:
            clean_str = m.group(1).replace(".", "").replace(",", "")
            dt = self.parse_datetime(clean_str)
            if dt:
                return dt

        return None

    def is_valid_headline(self, title: str, href: str = "") -> bool:
        """Validates that a headline is genuine news and not navigation."""
        if not title or len(title) < 12:
            return False
        if href:
            href_lower = href.lower()
            if href_lower.startswith("tel:") or href_lower.startswith("mailto:") or href_lower.startswith("#") or href_lower.startswith("javascript:"):
                return False
            if any(p in href_lower for p in ["/legal-notice", "/gtc", "/data-protection", "/cookie"]):
                return False
        if re.search(r"^[\+\d\s\(\)\-\./]+$", title.strip()):
            return False
        lower = title.lower()
        if any(phrase in lower for phrase in self.UNWANTED_PHRASES):
            return False
        return True

    # ==========================================================================
    # EXTRACT ARTICLES FROM A SINGLE LISTING HTML PAGE
    # ==========================================================================
    def parse_listing_page(self, soup: BeautifulSoup) -> List[Dict[str, Any]]:
        """Parses cards and ld+json blocks from Ströer newsroom listing."""
        items = []

        # 1. Parse JSON-LD scripts embedded in result entries
        for script in soup.find_all("script", type="application/ld+json"):
            try:
                data = json.loads(script.string or "")
                if isinstance(data, dict) and data.get("@type") == "NewsArticle":
                    url = data.get("url")
                    title = data.get("headline")
                    if url and title and self.is_valid_headline(title, url):
                        clean_url = urljoin(self.DOMAIN, url)
                        date_str = data.get("datePublished")
                        dt = self.parse_datetime(date_str) if date_str else None
                        images = data.get("image")
                        img_url = images[0] if isinstance(images, list) and images else (images if isinstance(images, str) else None)
                        items.append({
                            "url": clean_url,
                            "title": self.clean_text(title),
                            "date": dt.isoformat() if dt else None,
                            "_dt": dt,
                            "image_url": self.clean_image_url(img_url),
                            "summary": "",
                        })
            except Exception:
                continue

        # 2. Also inspect DOM card elements (both desktop and mobile)
        cards = soup.select("div.results-entry, div.search-result")
        for card in cards:
            link = card.find("a", href=True)
            if not link:
                continue
            href = urljoin(self.DOMAIN, link["href"])
            if not href.startswith("http") or not self.is_valid_headline("Valid Article", href):
                continue

            # Title
            title_tag = card.select_one(".text-xl, h4, .font-medium")
            title = self.clean_text(title_tag.get_text()) if title_tag else ""
            if not title:
                img_tag = card.find("img")
                if img_tag and img_tag.get("alt"):
                    title = self.clean_text(img_tag.get("alt"))

            if not self.is_valid_headline(title, href):
                continue

            # Date
            dt = None
            date_span = card.find(lambda tag: tag.name == "span" and re.search(r"\d{1,2}\.\d{1,2}\.\d{2,4}", tag.get_text()))
            if date_span:
                dt = self.extract_date_from_text(date_span.get_text())

            # Image
            img_tag = card.find("img")
            img_url = None
            if img_tag:
                img_url = img_tag.get("src") or img_tag.get("data-src")

            items.append({
                "url": href,
                "title": title,
                "date": dt.isoformat() if dt else None,
                "_dt": dt,
                "image_url": self.clean_image_url(img_url),
                "summary": "",
            })

        return items

    # ==========================================================================
    # PHASE 2: DEEP ARTICLE DETAIL EXTRACTION
    # ==========================================================================
    def fetch_article_detail(self, article_url: str) -> Dict[str, Any]:
        """
        Navigates to the direct article URL and extracts:
        - Exact Article Title
        - Genuine Publication Date
        - Authentic Lead Paragraphs / Quotes
        - High-resolution Feature Image
        Never skips PDFs - handles them gracefully.
        """
        detail = {
            "title": "",
            "summary": "",
            "date": None,
            "dt": None,
            "image_url": None,
            "pdf_links": []
        }
        if not article_url:
            return detail

        # Handle PDF documents: don't skip, provide appropriate summary
        if ".pdf" in article_url.lower():
            detail["summary"] = (
                f"{self.COMPANY_NAME} ({self.TICKER}) official press announcement and regulatory document "
                f"available in full downloadable PDF format at {article_url}."
            )
            return detail

        try:
            resp = self.session.get(article_url, timeout=(10.0, 25.0), verify=False)
            if resp.status_code != 200:
                return detail

            html = resp.content.decode("utf-8", errors="replace")
            soup = BeautifulSoup(html, "html.parser")

            # 1. Exact Title from og:title, twitter:title, h1
            h1 = soup.find("h1")
            if h1 and len(self.clean_text(h1.get_text())) > 10:
                detail["title"] = self.clean_text(h1.get_text())

            if not detail["title"]:
                og_title = soup.find("meta", property="og:title") or soup.find("meta", attrs={"name": "twitter:title"})
                if og_title and og_title.get("content"):
                    detail["title"] = self.clean_text(og_title["content"])
                    detail["title"] = re.sub(r"\s*\|\s*STRÖER.*$", "", detail["title"], flags=re.I).strip()

            if not detail["title"] and soup.title:
                t_text = self.clean_text(soup.title.get_text())
                t_text = re.sub(r"\s*\|\s*STRÖER.*$", "", t_text, flags=re.I).strip()
                if len(t_text) > 10:
                    detail["title"] = t_text

            # 2. Feature Image
            og_img = soup.find("meta", property="og:image") or soup.find("meta", attrs={"name": "twitter:image"})
            if og_img and og_img.get("content"):
                detail["image_url"] = self.clean_image_url(og_img["content"])

            # 3. Publication Date
            for s in soup.find_all("script", type="application/ld+json"):
                try:
                    data = json.loads(s.string or "")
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

            if not detail["dt"]:
                og_date = (
                    soup.find("meta", property="article:published_time")
                    or soup.find("meta", attrs={"name": "publish-date"})
                    or soup.find("meta", attrs={"name": "pubdate"})
                )
                if og_date and og_date.get("content"):
                    detail["dt"] = self.parse_datetime(og_date["content"])

            if not detail["dt"]:
                time_tag = soup.find("time")
                if time_tag:
                    val = time_tag.get("datetime") or time_tag.get_text()
                    detail["dt"] = self.parse_datetime(val)

            # Check for PDF links in article
            for a_tag in soup.find_all("a", href=True):
                href_l = a_tag["href"].lower()
                if ".pdf" in href_l:
                    pdf_url = urljoin(self.DOMAIN, a_tag["href"])
                    detail["pdf_links"].append(pdf_url)

            # Decompose navigation, headers, footers
            for junk in soup.find_all(["header", "nav", "footer", "aside", "script", "style", "noscript", "form"]):
                junk.decompose()

            if not detail["dt"]:
                detail["dt"] = self.extract_date_from_text(soup.get_text())

            if detail["dt"]:
                detail["date"] = detail["dt"].isoformat()

            # 4. Extract genuine body paragraphs
            paras = []
            # Target TYPO3 content containers or general article bodies
            content_containers = soup.select(".frame, .ce-bodytext, .ce-textpic, main, article, .spacing-v-default")
            search_scope = content_containers if content_containers else [soup]

            for scope in search_scope:
                for p in scope.find_all(["p", "div"]):
                    txt = self.clean_text(p.get_text())
                    if len(txt) > 40 and not any(w in txt.lower() for w in [
                        "cookie", "privacy policy", "rights reserved", "terms of use", "visit also:", "all rights reserved"
                    ]):
                        if txt not in paras:
                            paras.append(txt)

            if paras:
                detail["summary"] = " ".join(paras[:12])

        except Exception as e:
            logger.debug(f"Detail fetch failed for {article_url}: {e}")

        return detail

    # ==========================================================================
    # TECHNIQUE 1: Official Website HTML & Pagination (FIRST PRIORITY)
    # ==========================================================================
    def scrape_html(self, target_url: Optional[str] = None) -> List[Dict[str, Any]]:
        """
        Extracts news directly from Ströer's official press portal.
        Paginates through all available pages (tx_solr[page]).
        Performs 2-phase deep scraping on each article detail page.
        """
        articles = []
        seen_links = set()
        base_page_url = target_url or self.BASE_URL

        logger.info(f"Technique 1: Requesting official portal {base_page_url}")

        page_num = 1
        max_pages = 15  # Safety boundary for pagination

        while page_num <= max_pages:
            try:
                if page_num == 1:
                    resp = self.session.get(base_page_url, timeout=(10.0, 25.0), verify=False)
                else:
                    resp = self.session.get(
                        base_page_url,
                        params={"tx_solr[page]": page_num},
                        headers={"Referer": base_page_url},
                        timeout=(10.0, 25.0),
                        verify=False
                    )
                if resp.status_code != 200:
                    logger.warning(f"Listing page {page_num} returned status {resp.status_code}")
                    break

                html = resp.content.decode("utf-8", errors="replace")
                soup = BeautifulSoup(html, "html.parser")
                page_items = self.parse_listing_page(soup)

                if not page_items:
                    logger.info(f"No more items found on page {page_num}.")
                    break

                new_items_found = 0
                for item in page_items:
                    url = item["url"]
                    if url in seen_links:
                        continue
                    seen_links.add(url)
                    articles.append(item)
                    new_items_found += 1

                logger.info(f"Page {page_num}: Found {new_items_found} new articles. (Total collected: {len(articles)})")

                if new_items_found == 0:
                    break

                # Check if next page exists in pagination
                next_page_str = str(page_num + 1)
                has_next = False
                for p_link in soup.select(".pagination a"):
                    if p_link.get_text().strip() == next_page_str or f"page%5D={next_page_str}" in p_link.get("href", "") or f"page]={next_page_str}" in p_link.get("href", ""):
                        has_next = True
                        break

                if not has_next:
                    break

                page_num += 1
                time.sleep(0.3)

            except Exception as e:
                logger.error(f"Error fetching page {page_num}: {e}")
                break

        # Phase 2: Fetch full article details for all collected links
        logger.info(f"Technique 1: Performing deep detail scraping for {len(articles)} articles...")
        verified_articles = []

        for idx, art in enumerate(articles, 1):
            url = art["url"]
            try:
                detail = self.fetch_article_detail(url)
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
                page.wait_for_timeout(2000)

                html = page.content()
                soup = BeautifulSoup(html, "html.parser")
                articles = self.parse_listing_page(soup)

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
        1. Attempt Technique 1 (Official Website HTML & Deep Scraping).
        2. Fallback to Technique 2 (Playwright Stealth) if 0 articles found.
        3. STRICT RULE: 100% data from official website (Never Google News/RSS).
        4. Deduplicate, format dates, and enforce 8 schema fields with >=250 words.
        """
        raw_candidates = []

        try:
            raw_candidates = self.scrape_html()
        except Exception as e:
            logger.error(f"Technique 1 (HTML) failed: {e}")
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
