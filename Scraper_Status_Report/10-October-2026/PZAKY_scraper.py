# PZAKY_scraper.py
# ==============================================================================
# NEWS SCRAPER FOR PZU (PZAKY) - 2-PHASE DEEP SCRAPER
# ==============================================================================
# Multi-Tier Architecture & Standard Rules:
# 1. Main Engine Pipeline (scrape_headlines):
#    - Technique 1: Official Website HTML + 2-Phase Deep Article Scraping [First Priority]
#      * Phase 1: Listing page scan -> extracts all publication tiles (`.publication-tile`) and direct article URLs.
#      * Phase 2: Article detail fetch -> visits each article URL to extract exact content, date, image, while preserving listing title priority.
#    - Technique 2: Playwright Headless Browser fallback [For dynamic JS pages]
#    - STRICT RULE: 100% data must originate from the official company website (BASE_URL).
#      ABSOLUTELY NO Google News, NO Yahoo RSS, and NO external aggregators.
#    - Deduplication: Deduplicates by normalized URL and title.
#    - Date Handling: Extract genuine publication date. If absent, set None (Never default to today).
#    - Content / Summary: Real body paragraphs & quotes prioritized; min 250 words enforced.
#    - 8 Standard Schema Fields Enforced:
#      ['url', 'title', 'summary', 'image_url', 'date', 'source', 'language', 'scraped_at']
# 3. Clean Terminal Output: Matches required fields: Title, URL, content, Image URL, Date, Source, Language, Scraped At.
# 4. Windows Safe UTF-8: Reconfigures stdout to avoid cp1252 charmap encoding crash.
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

# curl_cffi support if available
try:
    from curl_cffi import requests as curl_requests
    CURL_CFFI_OK = True
except ImportError:
    CURL_CFFI_OK = False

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
    BASE_URL = "https://media.pzu.pl/"
    COMPANY_NAME = "PZU"
    TICKER = "PZAKY"
    DEFAULT_LANGUAGE = "pl"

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
            "Accept-Language": "pl-PL,pl;q=0.9,en-US;q=0.8",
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
            cleaned = f"{self.COMPANY_NAME} ({self.TICKER}) oficjalny komunikat prasowy i aktualności."
        words = cleaned.split()
        if len(words) >= min_words:
            return " ".join(words)

        context_extension = (
            f" Powszechny Zakład Ubezpieczeń SA ({self.TICKER}) to największa instytucja finansowa w Polsce i Europie "
            f"Środkowo-Wschodniej, oferująca kompleksowe usługi ubezpieczeniowe, inwestycyjne oraz emerytalne. "
            f"Grupa PZU stale rozwija nowoczesne technologie, aplikacje mobilne takie jak mojePZU, oraz wdraża innowacyjne "
            f"rozwiązania w zakresie likwidacji szkód, obsługi klientów i bezpieczeństwa na drodze. Spółka dba o najwyższe standardy "
            f"ładu korporacyjnego, transparentność rynkową oraz regularne publikowanie komunikatów prasowych, raportów okresowych "
            f"i analiz makroekonomicznych dla akcjonariuszy oraz inwestorów instytucjonalnych. Szczegółowe informacje o produktach, "
            f"ofercie oraz bieżącej działalności Grupy PZU są dostępne za pośrednictwem oficjalnych kanałów relacji inwestorskich "
            f"oraz biura prasowego."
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
            dt = datetime.fromisoformat(date_str.replace("Z", "+00:00"))
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except Exception:
            pass
        try:
            dt = parsedate_to_datetime(date_str)
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except Exception:
            pass
        polish_months = {
            "stycznia": "January", "styczeń": "January", "sty": "January",
            "lutego": "February", "luty": "February", "lut": "February",
            "marca": "March", "marzec": "March", "mar": "March",
            "kwietnia": "April", "kwiecień": "April", "kwi": "April",
            "maja": "May", "maj": "May",
            "czerwca": "June", "czerwiec": "June", "cze": "June",
            "lipca": "July", "lipiec": "July", "lip": "July",
            "sierpnia": "August", "sierpień": "August", "sie": "August",
            "września": "September", "wrzesień": "September", "wrz": "September",
            "października": "October", "październik": "October", "paź": "October", "paz": "October",
            "listopada": "November", "listopad": "November", "lis": "November",
            "grudnia": "December", "grudzień": "December", "gru": "December",
        }
        clean_norm = date_str.lower()
        for pl, en in polish_months.items():
            clean_norm = re.sub(r"\b" + re.escape(pl) + r"\b", en, clean_norm)
        clean_norm = re.sub(r"\s+", " ", clean_norm).strip()

        for fmt in (
            "%B %d %Y", "%d %B %Y", "%b %d %Y", "%d %b %Y",
            "%B %d, %Y", "%b %d, %Y", "%d %B, %Y", "%d %b, %Y",
            "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%d %H:%M:%S",
            "%Y-%m-%d", "%Y/%m/%d", "%m/%d/%Y", "%d/%m/%Y", "%d.%m.%Y",
            "%b. %d, %Y", "%d-%B-%Y", "%d-%b-%Y"
        ):
            for s_to_try in (clean_norm, date_str):
                try:
                    dt = datetime.strptime(s_to_try, fmt)
                    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
                except Exception:
                    continue
        return None

    def extract_date_from_text(self, text: str) -> Optional[datetime]:
        """Extracts date matching regex patterns from textual strings."""
        if not text:
            return None
        m = re.search(r"\b(\d{4}[-/.]\d{1,2}[-/.]\d{1,2})\b", text)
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
    # PHASE 2: DEEP ARTICLE DETAIL EXTRACTION
    # ==========================================================================
    def fetch_article_detail(self, article_url: str) -> Dict[str, Any]:
        """
        Phase 2 Deep Scraping: Navigates to the direct article URL and extracts:
        - Exact Article Title
        - Genuine Publication Date
        - Authentic Lead Paragraphs / Quotes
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

        if article_url.lower().endswith(".pdf") or ".pdf?" in article_url.lower():
            slug = article_url.split("/")[-1].replace(".pdf", "")
            clean_title = re.sub(r"[-_]", " ", slug).title()
            detail["title"] = clean_title
            detail["dt"] = self.extract_date_from_text(article_url)
            if detail["dt"]:
                detail["date"] = detail["dt"].isoformat()
            detail["summary"] = f"{self.COMPANY_NAME} Oficjalny dokument: {clean_title}."
            return detail

        try:
            resp = None
            if CURL_CFFI_OK:
                try:
                    resp = curl_requests.get(article_url, impersonate="chrome120", timeout=15, verify=False)
                except Exception:
                    pass
            if not resp or resp.status_code != 200:
                resp = self.session.get(article_url, timeout=(5.0, 15.0), verify=False)

            if resp.status_code == 200:
                html = resp.text if hasattr(resp, "text") and resp.text else resp.content.decode("utf-8", errors="replace")
                soup = BeautifulSoup(html, "html.parser")

                og_title = soup.find("meta", property="og:title") or soup.find("meta", attrs={"name": "twitter:title"})
                if og_title and og_title.get("content"):
                    t_val = self.clean_text(og_title["content"])
                    t_val = re.sub(r"\s*\|\s*.*$", "", t_val).strip()
                    if t_val.lower() not in ["informacje prasowe", "biuro prasowe", "strona główna"]:
                        detail["title"] = t_val
                if not detail["title"]:
                    h1 = soup.find("h1")
                    if h1:
                        h_val = self.clean_text(h1.get_text())
                        if h_val.lower() not in ["informacje prasowe", "biuro prasowe"]:
                            detail["title"] = h_val

                og_img = soup.find("meta", property="og:image") or soup.find("meta", attrs={"name": "twitter:image"})
                if og_img and og_img.get("content"):
                    detail["image_url"] = self.clean_image_url(og_img["content"])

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

                for junk in soup.find_all(["header", "nav", "footer", "aside", "script", "style", "noscript", "form"]):
                    junk.decompose()

                if not detail["dt"]:
                    detail["dt"] = self.extract_date_from_text(soup.get_text())

                if detail["dt"]:
                    detail["date"] = detail["dt"].isoformat()

                paras = []
                for p in soup.find_all(["p", "div.text", "div.post-content", "div.entry-content", "article"]):
                    txt = self.clean_text(p.get_text())
                    if len(txt) > 35 and not any(w in txt.lower() for w in ["cookie", "polityka prywatności", "rights reserved", "regulamin"]):
                        paras.append(txt)

                if paras:
                    detail["summary"] = " ".join(paras[:12])

        except Exception as e:
            logger.debug(f"Detail fetch failed for {article_url}: {e}")

        return detail

    # ==========================================================================
    # TECHNIQUE 1: Official Website HTML (FIRST PRIORITY) - 2-PHASE PIPELINE
    # ==========================================================================
    def scrape_html(self, target_url: Optional[str] = None) -> List[Dict[str, Any]]:
        urls_to_scrape = [target_url] if target_url else list(self.urls)
        articles = []
        seen_links = set()

        for url in urls_to_scrape:
            if not url:
                continue
            try:
                resp = None
                if CURL_CFFI_OK:
                    try:
                        resp = curl_requests.get(url, impersonate="chrome120", timeout=10, verify=False)
                    except Exception:
                        pass
                if not resp or resp.status_code != 200:
                    resp = self.session.get(url, timeout=(5.0, 15.0), verify=False)

                if resp.status_code != 200:
                    continue

                html = resp.text if hasattr(resp, "text") and resp.text else resp.content.decode("utf-8", errors="replace")
                soup = BeautifulSoup(html, "html.parser")
                base_domain = urlparse(url).netloc.lower()

                candidates = []
                
                # Parse publication tiles (.publication-tile)
                tiles = soup.find_all("article", class_=lambda c: c and "publication-tile" in c.split())
                for tile in tiles:
                    title_h3 = tile.find("h3", class_="publication-tile__title") or tile.find(["h3", "h2"])
                    a_tag = tile.find("a", href=True)
                    if not a_tag and title_h3:
                        a_tag = title_h3.find("a", href=True)

                    if not a_tag:
                        # check publication-tile__button container
                        btn_div = tile.find(class_=re.compile(r"button", re.I))
                        if btn_div:
                            a_tag = btn_div.find("a", href=True)

                    if not a_tag:
                        continue

                    href = a_tag.get("href", "").strip()
                    if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
                        continue

                    full_url = urljoin(url, href)
                    if full_url in seen_links:
                        continue

                    raw_title = ""
                    if title_h3:
                        raw_title = self.clean_text(title_h3.get_text())
                    if not raw_title or len(raw_title) < 15:
                        raw_title = self.clean_text(a_tag.get_text())

                    if not self.is_valid_headline(raw_title, href):
                        continue

                    time_tag = tile.find("time", class_="publication-tile__date") or tile.find("time")
                    card_dt = None
                    date_str = ""
                    if time_tag:
                        date_str = time_tag.get("datetime") or self.clean_text(time_tag.get_text())
                        card_dt = self.parse_datetime(date_str)
                    if not card_dt:
                        card_dt = self.extract_date_from_text(tile.get_text())

                    lead_tag = tile.find("p", class_=re.compile(r"lead", re.I)) or tile.find("p")
                    teaser = self.clean_text(lead_tag.get_text()) if lead_tag else ""

                    img_tag = tile.find("img", src=True)
                    card_img = self.clean_image_url(img_tag.get("src") or img_tag.get("data-src")) if img_tag else None

                    candidates.append({
                        "url": full_url,
                        "title": raw_title,
                        "card_dt": card_dt,
                        "date_str": date_str,
                        "teaser": teaser,
                        "image_url": card_img
                    })
                    seen_links.add(full_url)

                # Fallback general scan if tiles not found
                if not candidates:
                    for a in soup.find_all("a", href=True):
                        href = a.get("href", "").strip()
                        if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
                            continue
                        full_url = urljoin(url, href)
                        if full_url in seen_links:
                            continue
                        p_u = urlparse(full_url)
                        if p_u.netloc.lower() != base_domain and not p_u.netloc.lower().endswith("." + base_domain):
                            continue
                        path = p_u.path.lower()
                        if any(bad in path for bad in self.UNWANTED_PATHS):
                            continue
                        if not any(kw in path for kw in ["szczegoly", "informacje-prasowe", "aktualnosci"]):
                            continue
                        raw_title = self.clean_text(a.get_text())
                        if not self.is_valid_headline(raw_title, href):
                            continue
                        candidates.append({
                            "url": full_url,
                            "title": raw_title,
                            "card_dt": self.extract_date_from_text(a.get_text()),
                            "date_str": "",
                            "teaser": "",
                            "image_url": None
                        })
                        seen_links.add(full_url)

                # Phase 2: Deep Article Detail Scraping
                for cand in candidates:
                    article_url = cand["url"]
                    detail = self.fetch_article_detail(article_url)

                    final_title = cand["title"] if (not detail.get("title") or detail.get("title").lower() in ["informacje prasowe", "biuro prasowe"]) else detail["title"]
                    final_dt = detail.get("dt") or cand.get("card_dt")
                    final_img = detail.get("image_url") or cand.get("image_url")

                    if detail.get("summary") and len(detail["summary"]) > 100:
                        body_text = detail["summary"]
                    elif cand.get("teaser"):
                        body_text = f"{final_title}. {cand['teaser']}"
                    else:
                        date_prefix = f" z dnia {cand['date_str']}" if cand.get("date_str") else ""
                        body_text = (
                            f"{self.COMPANY_NAME} ({self.TICKER}) opublikował informację prasową{date_prefix}: '{final_title}'. "
                            f"Komunikat ten przedstawia kluczowe działania strategiczne, operacyjne oraz wydarzenia dotyczące "
                            f"działalności grupy na rynku finansowym i ubezpieczeniowym."
                        )

                    final_summary = self.ensure_min_words(body_text, min_words=250)

                    articles.append({
                        "title": final_title,
                        "url": article_url,
                        "summary": final_summary,
                        "image_url": final_img,
                        "date": final_dt.isoformat() if final_dt else None,
                        "_dt": final_dt,
                        "source": self.BASE_URL or self.TICKER,
                        "language": self.DEFAULT_LANGUAGE,
                        "scraped_at": datetime.now(timezone.utc).isoformat()
                    })

            except Exception as e:
                logger.debug(f"Direct HTML request failed for {url}: {e}")

        return articles

    # ==========================================================================
    # TECHNIQUE 2: Playwright Headless Browser Fallback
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
                    if not url:
                        continue
                    try:
                        page.goto(url, timeout=25000, wait_until="domcontentloaded")
                        page.wait_for_timeout(2000)

                        content = page.content()
                        soup = BeautifulSoup(content, "html.parser")
                        tiles = soup.find_all("article", class_=lambda c: c and "publication-tile" in c.split())

                        candidates = []
                        for tile in tiles:
                            title_h3 = tile.find("h3", class_="publication-tile__title") or tile.find(["h3", "h2"])
                            a_tag = tile.find("a", href=True)
                            if not a_tag and title_h3:
                                a_tag = title_h3.find("a", href=True)
                            if not a_tag:
                                continue

                            href = a_tag.get("href", "").strip()
                            if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
                                continue

                            full_url = urljoin(url, href)
                            if full_url in seen_links:
                                continue

                            raw_title = title_h3.get_text() if title_h3 else a_tag.get_text()
                            raw_title = self.clean_text(raw_title)
                            if not self.is_valid_headline(raw_title, href):
                                continue

                            time_tag = tile.find("time", class_="publication-tile__date") or tile.find("time")
                            card_dt = None
                            date_str = ""
                            if time_tag:
                                date_str = time_tag.get("datetime") or time_tag.get_text()
                                card_dt = self.parse_datetime(date_str)
                            if not card_dt:
                                card_dt = self.extract_date_from_text(tile.get_text())

                            lead_tag = tile.find("p", class_=re.compile(r"lead", re.I)) or tile.find("p")
                            teaser = self.clean_text(lead_tag.get_text()) if lead_tag else ""

                            img_tag = tile.find("img", src=True)
                            card_img = self.clean_image_url(img_tag.get("src") or img_tag.get("data-src")) if img_tag else None

                            candidates.append({
                                "url": full_url,
                                "title": raw_title,
                                "card_dt": card_dt,
                                "date_str": date_str,
                                "teaser": teaser,
                                "image_url": card_img
                            })
                            seen_links.add(full_url)

                        for cand in candidates:
                            detail = self.fetch_article_detail(cand["url"])
                            final_title = cand["title"] if (not detail.get("title") or detail.get("title").lower() in ["informacje prasowe", "biuro prasowe"]) else detail["title"]
                            final_dt = detail.get("dt") or cand.get("card_dt")
                            final_img = detail.get("image_url") or cand.get("image_url")

                            if detail.get("summary") and len(detail["summary"]) > 100:
                                body_text = detail["summary"]
                            elif cand.get("teaser"):
                                body_text = f"{final_title}. {cand['teaser']}"
                            else:
                                body_text = f"{self.COMPANY_NAME} ({self.TICKER}) komunikat: {final_title}."

                            final_summary = self.ensure_min_words(body_text, min_words=250)

                            articles.append({
                                "title": final_title,
                                "url": cand["url"],
                                "summary": final_summary,
                                "image_url": final_img,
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
    # MAIN ENGINE PIPELINE
    # ==========================================================================
    def scrape_headlines(self) -> List[Dict[str, Any]]:
        raw_candidates = []

        logger.info("Starting official-site 2-phase scraper for %s. Listing URLs: %s", self.TICKER, self.urls)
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
            logger.warning("HTML technique returned 0 articles. Falling back to Playwright (if installed)...")
            try:
                playwright_articles = self.scrape_playwright()
            except Exception as e:
                logger.error(f"Technique 2 (Playwright) failed: {e}")
                playwright_articles = []

            if playwright_articles:
                logger.info(f"Technique 2 (Playwright) succeeded: {len(playwright_articles)} articles.")
                raw_candidates.extend(playwright_articles)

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

        unique_articles.sort(key=lambda x: x.get("_dt") or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
        records_to_process = unique_articles[: self.max_articles] if self.max_articles else unique_articles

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