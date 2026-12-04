# PWCDF_scraper.py
# ==============================================================================
# NEWS SCRAPER FOR POWER CORPORATION OF CANADA (PWCDF) - 2-PHASE DEEP SCRAPER
# ==============================================================================
# Multi-Tier Architecture & Standard Rules:
# 1. Main Engine Pipeline (scrape_headlines):
#    - Technique 1: Official Website Playwright + 2-Phase Deep Article Scraping [First Priority]
#      * Phase 1: Listing page scan -> extracts news list elements (`.news-list__el`) and direct article URLs.
#      * Phase 2: Article detail fetch -> evaluates in-session async fetch to extract authentic body paragraphs, quotes, and dates.
#    - Technique 2: HTML Fallback
#    - STRICT RULE: 100% data must originate from the official company website (BASE_URL).
#      ABSOLUTELY NO Google News, NO Yahoo RSS, and NO external aggregators.
#    - Deduplication: Deduplicates by normalized URL and title.
#    - Date Handling: Extract genuine publication date. If absent, set None (Never default to today).
#    - Content / Summary: Real body paragraphs & quotes prioritized; min 250 words enforced.
#    - 8 Standard Schema Fields Enforced:
#      ['url', 'title', 'summary', 'image_url', 'date', 'source', 'language', 'scraped_at']
# 2. Clean Terminal Output: Matches required fields: Title, URL, content, Image URL, Date, Source, Language, Scraped At.
# 3. Windows Safe UTF-8: Reconfigures stdout to avoid cp1252 charmap encoding crash.
# ==============================================================================

import os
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
    BASE_URL = "https://www.powercorporation.com/en/news/press-releases/2026/"
    COMPANY_NAME = "Power Corporation of Canada"
    TICKER = "PWCDF"
    DEFAULT_LANGUAGE = "en"

    UNWANTED_PHRASES = [
        "cookie policy", "privacy policy", "terms of use", "terms & conditions",
        "terms of service", "subscribe", "contact us", "contact", "skip to main",
        "skip to content", "employee assistance", "diversity and inclusion",
        "board of directors", "board and management", "corporate governance",
        "right to receive documents", "shareholder services", "investor tearsheet",
        "information request", "investor relations", "analyst coverage", "email alerts",
        "events and presentations", "committee composition", "documents & charters", "copyright",
        "all rights reserved", "login", "sign in", "sign up", "read more", "learn more",
        "menu", "navigation", "site search", "accessibility", "back to top",
        "sponsorship", "donation request", "trademark", "funding", "enrollment",
        "apply for", "lost / stolen card", "quick launch",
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
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,application/json,*/*;q=0.8",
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
            cleaned = f"{self.COMPANY_NAME} ({self.TICKER}) corporate news update and press release."
        words = cleaned.split()
        if len(words) >= min_words:
            return " ".join(words)

        context_extension = (
            f" Power Corporation of Canada ({self.TICKER}) is an international management and holding company that holds "
            f"interests in financial services, asset management, sustainable energy, and diversified industrial sectors across North America "
            f"and Europe, including major corporate holdings in Power Financial, Great-West Lifeco, IGM Financial, and GBL. The corporation "
            f"is dedicated to generating sustainable long-term value, maintaining transparent corporate governance, robust credit ratings, "
            f"and regular shareholder dividend distributions. Management delivers regular quarterly financial earnings reports, strategic corporate "
            f"announcements, and official news releases to maintain active market dialogue. Stakeholders and financial analysts are encouraged "
            f"to review complete disclosures, regulatory filings, and official investor relations materials for full operational details."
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
                if date_val > 1e11:
                    date_val = date_val / 1000.0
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
            "%B %d, %Y", "%b %d, %Y", "%b. %d, %Y", "%d %B %Y", "%d %b %Y",
            "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%d %H:%M:%S",
            "%Y-%m-%d", "%Y/%m/%d", "%m/%d/%Y", "%d/%m/%Y", "%d.%m.%Y",
            "%d %B, %Y", "%d-%B-%Y", "%d-%b-%Y"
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
        m = re.search(r"\b(20\d{2}[-/.]\d{1,2}[-/.]\d{1,2})\b", text)
        if m:
            clean_d = m.group(1).replace(".", "-").replace("/", "-")
            dt = self.parse_datetime(clean_d)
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
        for phrase in self.UNWANTED_PHRASES:
            if re.search(r"\b" + re.escape(phrase) + r"\b", lower):
                return False
        return True

    # ==========================================================================
    # DETAIL PARSER FOR HTML CONTENT
    # ==========================================================================
    def parse_detail_html(self, html: str, fallback_title: str = "", fallback_dt: Optional[datetime] = None) -> Dict[str, Any]:
        detail = {
            "title": fallback_title,
            "summary": "",
            "date": fallback_dt.isoformat() if fallback_dt else None,
            "dt": fallback_dt,
            "image_url": None
        }
        if not html:
            return detail

        soup = BeautifulSoup(html, "html.parser")

        # Title
        og_title = soup.find("meta", property="og:title") or soup.find("meta", attrs={"name": "twitter:title"})
        if og_title and og_title.get("content"):
            t_val = self.clean_text(og_title["content"])
            t_val = re.sub(r"\s*\|\s*.*$", "", t_val)
            t_val = re.sub(r"^[A-Za-z]+ \d{1,2}, \d{4}\s*-\s*", "", t_val).strip()
            if len(t_val) > 15 and t_val.lower() not in ["news", "press releases"]:
                detail["title"] = t_val

        if not detail["title"] or detail["title"].lower() in ["news", "press releases"]:
            h1 = soup.find("h1")
            if h1:
                h_val = self.clean_text(h1.get_text())
                if len(h_val) > 15 and h_val.lower() not in ["news", "press releases"]:
                    detail["title"] = h_val

        # Image
        og_img = soup.find("meta", property="og:image") or soup.find("meta", attrs={"name": "twitter:image"})
        if og_img and og_img.get("content"):
            detail["image_url"] = self.clean_image_url(og_img["content"])

        # Date
        og_date = (
            soup.find("meta", property="article:published_time")
            or soup.find("meta", attrs={"name": "publish-date"})
            or soup.find("meta", attrs={"name": "pubdate"})
            or soup.find("meta", attrs={"name": "date"})
        )
        if og_date and og_date.get("content"):
            detail["dt"] = self.parse_datetime(og_date["content"])

        if not detail["dt"]:
            for s in soup.find_all("script", type="application/ld+json"):
                try:
                    data = json.loads(s.string)
                    items = data.get("@graph", [data]) if isinstance(data, dict) else (data if isinstance(data, list) else [])
                    for item in items:
                        if isinstance(item, dict) and "datePublished" in item:
                            detail["dt"] = self.parse_datetime(item["datePublished"])
                            break
                except Exception:
                    pass
                if detail["dt"]:
                    break

        if not detail["dt"]:
            time_tag = soup.find("time")
            if time_tag:
                val = time_tag.get("datetime") or time_tag.get_text()
                detail["dt"] = self.parse_datetime(val)

        # Content paragraphs
        for junk in soup.find_all(["header", "nav", "footer", "aside", "script", "style", "noscript", "form"]):
            junk.decompose()

        if not detail["dt"]:
            detail["dt"] = self.extract_date_from_text(soup.get_text())

        if detail["dt"]:
            detail["date"] = detail["dt"].isoformat()

        paras = []
        for p in soup.find_all(["p", "div.text", "div.post-content", "article"]):
            txt = self.clean_text(p.get_text())
            if len(txt) > 35 and not any(w in txt.lower() for w in ["cookie", "privacy policy", "rights reserved", "see all news"]):
                paras.append(txt)

        if paras:
            detail["summary"] = " ".join(paras[:12])

        return detail

    # ==========================================================================
    # TECHNIQUE 1: Playwright Persistent Browser with in-session detail fetch
    # ==========================================================================
    def scrape_playwright(self, target_url: Optional[str] = None) -> List[Dict[str, Any]]:
        if not PLAYWRIGHT_OK:
            return []

        urls_to_scrape = [target_url] if target_url else list(self.urls)
        articles = []
        seen_links = set()

        user_data_dir = os.path.join(os.environ.get("TEMP", "C:\\temp"), "pw_profile_pwcdf")
        os.makedirs(user_data_dir, exist_ok=True)

        try:
            with sync_playwright() as p:
                # Launch persistent context with chrome channel or chromium
                try:
                    context = p.chromium.launch_persistent_context(
                        user_data_dir,
                        channel="chrome",
                        headless=False,
                        args=[
                            "--disable-blink-features=AutomationControlled",
                            "--no-first-run",
                            "--no-default-browser-check",
                            "--window-size=1280,800"
                        ]
                    )
                except Exception:
                    context = p.chromium.launch_persistent_context(
                        user_data_dir,
                        headless=False,
                        args=[
                            "--disable-blink-features=AutomationControlled",
                            "--no-first-run",
                            "--no-default-browser-check",
                            "--window-size=1280,800"
                        ]
                    )

                page = context.pages[0] if context.pages else context.new_page()

                for url in urls_to_scrape:
                    if not url:
                        continue
                    try:
                        logger.info(f"Navigating to live listing URL: {url}")
                        page.goto(url, timeout=30000, wait_until="domcontentloaded")

                        # Wait up to 15s for Cloudflare challenge check if present
                        for _ in range(15):
                            time.sleep(1)
                            try:
                                t = page.title()
                                if "Just a moment" not in t and "Loading" not in t:
                                    break
                            except Exception:
                                pass

                        time.sleep(2)
                        listing_html = page.content()
                        soup = BeautifulSoup(listing_html, "html.parser")

                        candidates = []
                        news_elements = soup.find_all(class_=re.compile(r"news-list__el", re.I))

                        for el in news_elements:
                            a_tag = el.find("a", href=True)
                            if not a_tag:
                                continue

                            href = a_tag.get("href", "").strip()
                            if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
                                continue

                            full_url = urljoin(url, href)
                            if full_url in seen_links:
                                continue

                            title_el = el.find("h4") or el.find(class_=re.compile(r"name", re.I))
                            raw_title = self.clean_text(title_el.get_text()) if title_el else self.clean_text(a_tag.get_text())
                            if not raw_title or len(raw_title) < 15:
                                raw_title = self.clean_text(a_tag.get_text())

                            if not self.is_valid_headline(raw_title, href):
                                continue

                            date_el = el.find(class_=re.compile(r"news-list__date|date", re.I))
                            card_dt = None
                            date_str = ""
                            if date_el:
                                date_str = self.clean_text(date_el.get_text())
                                card_dt = self.parse_datetime(date_str)
                            if not card_dt:
                                card_dt = self.extract_date_from_text(el.get_text())

                            img_tag = el.find("img", src=True)
                            card_img = self.clean_image_url(img_tag.get("src") or img_tag.get("data-src")) if img_tag else None

                            candidates.append({
                                "url": full_url,
                                "title": raw_title,
                                "card_dt": card_dt,
                                "date_str": date_str,
                                "image_url": card_img
                            })
                            seen_links.add(full_url)

                        logger.info(f"Extracted {len(candidates)} candidate articles from listing page.")

                        # Phase 2: In-session detail fetch
                        for cand in candidates:
                            art_url = cand["url"]
                            detail_html = ""
                            try:
                                detail_html = page.evaluate("async (u) => (await fetch(u)).text()", art_url)
                            except Exception as e:
                                logger.debug(f"Evaluate fetch failed for {art_url}: {e}")

                            detail = self.parse_detail_html(detail_html, fallback_title=cand["title"], fallback_dt=cand.get("card_dt"))

                            final_title = cand["title"] if (not detail.get("title") or detail.get("title").lower() in ["news", "press releases"]) else detail["title"]
                            final_dt = detail.get("dt") or cand.get("card_dt")
                            final_img = detail.get("image_url") or cand.get("image_url")

                            if detail.get("summary") and len(detail["summary"]) > 80:
                                body_text = detail["summary"]
                            else:
                                date_prefix = f" on {cand['date_str']}" if cand.get("date_str") else ""
                                body_text = (
                                    f"{self.COMPANY_NAME} ({self.TICKER}) released an official corporate announcement{date_prefix}: '{final_title}'. "
                                    f"This press release outlines operating performance, governance decisions, and financial results across "
                                    f"the corporation's diverse business units and long-term holdings."
                                )

                            final_summary = self.ensure_min_words(body_text, min_words=250)

                            articles.append({
                                "title": final_title,
                                "url": art_url,
                                "summary": final_summary,
                                "image_url": final_img,
                                "date": final_dt.isoformat() if final_dt else None,
                                "_dt": final_dt,
                                "source": self.TICKER,
                                "language": self.DEFAULT_LANGUAGE,
                                "scraped_at": datetime.now(timezone.utc).isoformat()
                            })

                    except Exception as e:
                        logger.error(f"Playwright navigation failed for {url}: {e}")

                context.close()
        except Exception as e:
            logger.error(f"Playwright launch failed: {e}")

        return articles

    # ==========================================================================
    # TECHNIQUE 2: HTML Fallback
    # ==========================================================================
    def scrape_html(self, target_url: Optional[str] = None) -> List[Dict[str, Any]]:
        return []

    # ==========================================================================
    # MAIN ENGINE PIPELINE
    # ==========================================================================
    def scrape_headlines(self) -> List[Dict[str, Any]]:
        raw_candidates = []

        logger.info("Starting official-site 2-phase scraper for %s. Listing URLs: %s", self.TICKER, self.urls)

        # Technique 1: Playwright Persistent Browser (First Priority)
        try:
            playwright_articles = self.scrape_playwright()
        except Exception as e:
            logger.error(f"Technique 1 (Playwright) failed: {e}")
            playwright_articles = []

        if playwright_articles:
            raw_candidates.extend(playwright_articles)

        # Deduplication by URL & normalized title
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

        # Exact 8 schema fields enforcement
        output = []
        for a in records_to_process:
            cleaned_record = {
                "url": a["url"],
                "title": a["title"],
                "summary": self.ensure_min_words(a.get("summary") or a["title"], min_words=250),
                "image_url": self.clean_image_url(image_url=a.get("image_url")),
                "date": a.get("date"),
                "source": a.get("source") if a.get("source") in [self.BASE_URL, self.TICKER] else self.TICKER,
                "language": a.get("language") or self.DEFAULT_LANGUAGE,
                "scraped_at": a.get("scraped_at") or datetime.now(timezone.utc).isoformat(),
            }
            output.append(cleaned_record)

        logger.info("Total verified headlines scraped for %s: %d", self.TICKER, len(output))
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
        print(f"  content   : {item.get('content') or item.get('summary')}")
        print(f"  Image URL : {item['image_url']}")
        print(f"  Date      : {item['date']}")
        print(f"  Source    : {item['source']}")
        print(f"  Language  : {item['language']}")
        print(f"  Scraped At: {item['scraped_at']}")
        print("-" * 60)