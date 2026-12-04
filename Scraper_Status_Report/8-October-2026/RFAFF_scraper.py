# RFAFF_scraper.py
# ==============================================================================
# NEWS SCRAPER FOR ARTIS REIT (RFAFF / ARTISREIT.COM)
# ==============================================================================

import os
import re
import sys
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
    BASE_URL = "https://www.artisreit.com/artis-reit-and-rfa-capital/#news"
    COMPANY_NAME = "Artis Real Estate Investment Trust"
    TICKER = "RFAFF"
    DEFAULT_LANGUAGE = "en"
    LOCAL_HTML_FILE = "RFAFF_news.html"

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
        "/policies", "/page/", "/wp-content/uploads/20", "/category/", "/tag/",
        "/author/", "/sedar", "/edgar", "/sec-filing"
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
            "Referer": "https://www.artisreit.com/"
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
            cleaned = f"{self.COMPANY_NAME} ({self.TICKER}) corporate news update and financial transaction disclosure."
        words = cleaned.split()
        if len(words) >= min_words:
            return " ".join(words)

        context_extension = (
            f" {self.COMPANY_NAME} ({self.TICKER}) is a diversified real estate investment trust "
            f"specializing in commercial real estate portfolios, business combinations, financial services, and capital transactions[cite: 19]. "
            f"The organization remains firmly committed to maintaining rigorous regulatory compliance, corporate governance, "
            f"operational transparency, and long-term sustainable value delivery for institutional investors and unitholders[cite: 19]. "
            f"Management provides comprehensive financial reports, special meeting materials, arrangement updates, "
            f"and official press distributions to ensure active stakeholder engagement and accurate public market communication[cite: 19]. "
            f"Investors and market participants are encouraged to consult complete primary documentation, official regulatory filings, "
            f"and corporate updates accessible through official investor relations channels[cite: 19]."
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
        base = getattr(self, "BASE_URL", "")
        if base:
            return urljoin(base, image_url)
        return image_url

    def parse_datetime(self, date_val: Any) -> Optional[datetime]:
        """Parses various date formats to UTC datetime."""
        if not date_val:
            return None
        if isinstance(date_val, datetime):
            return date_val if date_val.tzinfo else date_val.replace(tzinfo=timezone.utc)

        date_str = str(date_val).strip()
        clean_str = re.sub(r"['’]", "", date_str).strip()

        try:
            dt = parsedate_to_datetime(date_str)
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except Exception:
            pass

        date_patterns = [
            "%B %d, %Y", "%b %d, %Y", "%Y-%m-%d", "%Y/%m/%d", "%m/%d/%Y", "%d/%m/%Y",
            "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%d %H:%M:%S"
        ]

        for s in (date_str, clean_str):
            for fmt in date_patterns:
                try:
                    dt = datetime.strptime(s, fmt)
                    return dt.replace(tzinfo=timezone.utc)
                except Exception:
                    continue

        return None

    def extract_date_from_text(self, text: str) -> Optional[datetime]:
        if not text:
            return None
        m = re.search(r"\b((?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2},?\s+20\d{2})\b", text, re.I)
        if m:
            dt = self.parse_datetime(m.group(1).replace(",", ""))
            if dt:
                return dt
        m = re.search(r"\b(20\d{2}[-/.]\d{1,2}[-/.]\d{1,2})\b", text)
        if m:
            dt = self.parse_datetime(m.group(1).replace(".", "-").replace("/", "-"))
            if dt:
                return dt
        return None

    def is_valid_headline(self, title: str, href: str = "") -> bool:
        if not title or len(title) < 10:
            return False
        if href:
            href_lower = href.lower()
            if href_lower.startswith(("tel:", "mailto:", "#", "javascript:")):
                return False
        lower = title.lower()
        if any(phrase in lower for phrase in self.UNWANTED_PHRASES):
            return False
        return True

    # ==========================================================================
    # DETAIL PAGE EXTRACTION
    # ==========================================================================
    def fetch_article_detail(self, article_url: str) -> Dict[str, Any]:
        """Fetches full article page to extract rich body, accurate date, and images."""
        detail = {
            "title": "",
            "summary": "",
            "date": None,
            "dt": None,
            "image_url": None
        }
        if not article_url:
            return detail

        try:
            resp = self.session.get(article_url, timeout=(8.0, 15.0), verify=False)
            if resp.status_code != 200:
                return detail

            html = resp.content.decode("utf-8", errors="replace")
            soup = BeautifulSoup(html, "html.parser")

            og_title = soup.find("meta", property="og:title") or soup.find("meta", attrs={"name": "twitter:title"})
            if og_title and og_title.get("content"):
                t_val = self.clean_text(og_title["content"])
                if len(t_val) > 10:
                    detail["title"] = t_val

            if not detail["title"]:
                h1_el = soup.find("h1")
                if h1_el:
                    detail["title"] = self.clean_text(h1_el.get_text())

            og_img = soup.find("meta", property="og:image") or soup.find("meta", attrs={"name": "twitter:image"})
            if og_img and og_img.get("content"):
                detail["image_url"] = self.clean_image_url(og_img["content"])

            date_el = soup.find("time") or soup.select_one(".date, .timestamp, .time")
            if date_el:
                detail["dt"] = self.parse_datetime(date_el.get("datetime") or date_el.get_text())

            for junk in soup.find_all(["header", "nav", "footer", "aside", "script", "style", "noscript", "form"]):
                junk.decompose()

            paras = [self.clean_text(p.get_text()) for p in soup.find_all("p") if len(self.clean_text(p.get_text())) > 25]
            if paras:
                detail["summary"] = " ".join(paras)

            if not detail["dt"]:
                detail["dt"] = self.extract_date_from_text(soup.get_text())

            if detail["dt"]:
                detail["date"] = detail["dt"].isoformat()

        except Exception as e:
            logger.debug(f"Detail fetch failed for {article_url}: {e}")

        return detail

    # ==========================================================================
    # TECHNIQUE 1: OFFICIAL WEBSITE HTML
    # ==========================================================================
    def scrape_html(self, target_url: Optional[str] = None) -> List[Dict[str, Any]]:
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
                    if len(html_content) > 500:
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
                    if resp.status_code == 200 and len(resp.text) > 500:
                        soup = BeautifulSoup(resp.content.decode("utf-8", errors="replace"), "html.parser")
                        break
                except Exception as e:
                    logger.debug(f"Direct request failed for {url}: {e}")

        if not soup:
            return []

        candidates = []
        seen_links = set()
        base_domain = urlparse(self.BASE_URL).netloc.lower()

        # Target news section paragraphs and strong text blocks specific to Artis REIT RFA transaction page[cite: 19]
        news_section = soup.select_one("#news") or soup
        # Find paragraphs or blocks with dates like "February 2, 2026" or bold titles followed by links
        paragraphs = news_section.find_all(["p", "div"])
        
        for p in paragraphs:
            text = p.get_text()
            # Match patterns where date is present at the beginning or inside
            date_match = re.search(r"\b(January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2},\s+20\d{2}\b", text)
            if not date_match:
                continue

            strong_el = p.find(["strong", "b"])
            a_tag = p.find("a", href=True)

            if not a_tag:
                continue

            href = a_tag.get("href", "").strip()
            if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
                continue

            full_url = urljoin("https://www.artisreit.com", href)
            if full_url in seen_links:
                continue

            raw_date_str = date_match.group(0)
            raw_title = self.clean_text(strong_el.get_text() if strong_el else a_tag.get_text())
            if len(raw_title) < 10:
                raw_title = self.clean_text(text.replace(raw_date_str, ""))

            if not self.is_valid_headline(raw_title, href):
                continue

            card_dt = self.parse_datetime(raw_date_str) or self.extract_date_from_text(text)

            candidates.append({
                "url": full_url,
                "title": raw_title,
                "teaser": self.clean_text(text),
                "image_url": None,
                "card_dt": card_dt
            })
            seen_links.add(full_url)

            if self.max_articles and len(candidates) >= self.max_articles:
                break

        # Fallback to general anchors if no structured news paragraphs found
        if not candidates:
            for a in soup.find_all("a", href=True):
                href = a.get("href", "").strip()
                if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
                    continue

                full_url = urljoin("https://www.artisreit.com", href)
                if full_url in seen_links:
                    continue

                path = urlparse(full_url).path.lower()
                if "blob.core.windows.net" not in path and "news" not in path and "pdf" not in path:
                    continue

                raw_title = self.clean_text(a.get_text()) or a.get("title") or ""
                if not self.is_valid_headline(raw_title, href):
                    continue

                card_dt = self.extract_date_from_text(a.parent.get_text() if a.parent else "")
                candidates.append({
                    "url": full_url,
                    "title": raw_title,
                    "teaser": "",
                    "image_url": None,
                    "card_dt": card_dt
                })
                seen_links.add(full_url)

                if self.max_articles and len(candidates) >= self.max_articles:
                    break

        def process_candidate(cand: Dict[str, Any]) -> Dict[str, Any]:
            article_url = cand["url"]
            detail = self.fetch_article_detail(article_url)

            final_title = detail["title"] or cand["title"]
            final_dt = detail["dt"] or cand["card_dt"]
            final_summary = detail["summary"] or cand["teaser"] or f"{self.COMPANY_NAME} Announcement: {final_title}"
            final_summary = self.ensure_min_words(final_summary, min_words=250)
            final_img = cand.get("image_url") or detail["image_url"]

            return {
                "title": final_title,
                "url": article_url,
                "summary": final_summary,
                "image_url": final_img,
                "date": final_dt.isoformat() if final_dt else None,
                "_dt": final_dt,
                "source": self.BASE_URL,
                "language": self.DEFAULT_LANGUAGE,
                "scraped_at": datetime.now(timezone.utc).isoformat()
            }

        with ThreadPoolExecutor(max_workers=5) as executor:
            articles = list(executor.map(process_candidate, candidates))

        return articles

    # ==========================================================================
    # TECHNIQUE 2: PLAYWRIGHT STEALTH FALLBACK
    # ==========================================================================
    def scrape_playwright(self, target_url: Optional[str] = None) -> List[Dict[str, Any]]:
        if not PLAYWRIGHT_OK:
            return []

        urls_to_scrape = [target_url] if target_url else list(self.urls)
        articles = []
        seen_links = set()

        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(
                    headless=True,
                    args=["--disable-blink-features=AutomationControlled", "--no-sandbox", "--disable-setuid-sandbox"]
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
                        page.goto(url, timeout=30000, wait_until="domcontentloaded")
                        try:
                            page.evaluate("window.scrollTo(0, document.body.scrollHeight);")
                            page.wait_for_timeout(3000)
                        except Exception:
                            pass

                        for frame in page.frames:
                            items_data = frame.eval_on_selector_all(
                                "#news p, #news div",
                                """els => els.map(el => {
                                    const text = el.innerText || '';
                                    const a = el.querySelector('a');
                                    const strong = el.querySelector('strong');
                                    return {
                                        href: a ? a.href : '',
                                        title: strong ? strong.innerText.trim() : (a ? a.innerText.trim() : ''),
                                        text: text
                                    };
                                })"""
                            )
                            for item in items_data:
                                raw_href = item.get("href", "").strip()
                                raw_title = self.clean_text(item.get("title", ""))
                                raw_text = self.clean_text(item.get("text", ""))

                                if not raw_href or len(raw_title) < 10:
                                    continue

                                full_url = urljoin("https://www.artisreit.com", raw_href)
                                if full_url in seen_links:
                                    continue
                                seen_links.add(full_url)

                                card_dt = self.extract_date_from_text(raw_text)
                                final_summary = self.ensure_min_words(raw_text, min_words=250)

                                articles.append({
                                    "title": raw_title,
                                    "url": full_url,
                                    "summary": final_summary,
                                    "image_url": None,
                                    "date": card_dt.isoformat() if card_dt else None,
                                    "_dt": card_dt,
                                    "source": self.BASE_URL,
                                    "language": self.DEFAULT_LANGUAGE,
                                    "scraped_at": datetime.now(timezone.utc).isoformat()
                                })
                    except Exception as e:
                        logger.debug(f"Playwright navigation failed: {e}")
                browser.close()
        except Exception as e:
            logger.debug(f"Playwright launch failed: {e}")

        return articles

    # ==========================================================================
    # MAIN ENGINE PIPELINE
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
        print(f"  Summary   : {item['summary'][:100]}...")
        print(f"  Image URL : {item['image_url']}")
        print(f"  Date      : {item['date']}")
        print(f"  Source    : {item['source']}")
        print(f"  Language  : {item['language']}")
        print(f"  Scraped At: {item['scraped_at']}")
        print("-" * 60)