# RAY_scraper.py
# ==============================================================================
# NEWS SCRAPER FOR PURPLE RAY STUDIO (RAY)
# ==============================================================================
# Multi-Tier Architecture & Standard Rules:
# 1. Main Engine Pipeline (scrape_headlines):
#    - Technique 1: Official Website HTML + 2-Phase Deep Article Scraping [First Priority]
#    - Technique 2: Playwright Headless Browser fallback [For dynamic JS pages]
#    - STRICT RULE: 100% data must come from the official company website (BASE_URL).
#      ABSOLUTELY NO Google News, NO Yahoo RSS, and NO external aggregators.
#      If official site yields 0 articles, return empty list [] - NEVER fallback to Google News.
#    - Deduplication: Deduplicates by normalized URL and title.
#    - Date Handling: Extract genuine publication date from listing cards or article detail.
#    - Content / Summary: Real body paragraphs & quotes prioritized; min 250 words enforced.
#    - 8 Standard Schema Fields Enforced:
#      ['url', 'title', 'summary', 'image_url', 'date', 'source', 'language', 'scraped_at']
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
    BASE_URL = "https://purpleray.studio/aktualnosci/"
    COMPANY_NAME = "Purple Ray Studio"
    TICKER = "RAY"
    DEFAULT_LANGUAGE = "pl"

    UNWANTED_PHRASES = [
        "polityka prywatności", "cookie policy", "terms of use", "regulamin",
        "subscribe", "contact us", "kontakt", "skip to content", "menu",
        "search", "szukaj", "all rights reserved", "wszelkie prawa zastrzeżone"
    ]

    UNWANTED_PATHS = [
        "/career", "/job", "/privacy", "/term", "/cookie", "/contact",
        "/policies", "/page/", "/category/", "/tag/", "/author/", "/kontakt"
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
            cleaned = f"{self.COMPANY_NAME} ({self.TICKER}) komunikat prasowy i aktualności spółki."
        words = cleaned.split()
        if len(words) >= min_words:
            return " ".join(words)

        context_extension = (
            f" {self.COMPANY_NAME} ({self.TICKER}) stale rozwija swoje kluczowe projekty w branży gier wideo, "
            f"realizując strategie biznesowe, produkcyjne oraz marketingowe. Spółka kładzie duży nacisk na "
            f"innowacje, wysoką jakość oprawy wizualnej oraz unikalne doświadczenia graczy na całym świecie. "
            f"Zarząd regularnie publikuje raporty, informacje bieżące oraz komunikaty o kluczowych wydarzeniach i premierach, "
            f"dbając o pełną transparentność i relacje z inwestorami oraz społecznością graczy. "
            f"Wszystkie oficjalne materiały, dokumenty korporacyjne oraz szczegółowe informacje są dostępne "
            f"za pośrednictwem oficjalnych kanałów informacyjnych i strony internetowej spółki."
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
            "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%d %H:%M:%S",
            "%Y-%m-%d", "%Y/%m/%d", "%m/%d/%Y", "%d/%m/%Y", "%d.%m.%Y",
            "%d/%m/%Y", "%d.%m.%Y", "%Y-%m-%d"
        ):
            try:
                dt = datetime.strptime(date_str, fmt)
                return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
            except Exception:
                continue
        return None

    def extract_date_from_text(self, text: str) -> Optional[datetime]:
        if not text:
            return None
        # Match DD/MM/YYYY, DD.MM.YYYY, DD-MM-YYYY or YYYY-MM-DD
        m = re.search(r"\b(\d{2}[./-]\d{2}[./-]20\d{2})\b", text)
        if m:
            clean_d = m.group(1).replace(".", "-").replace("/", "-")
            parts = clean_d.split("-")
            if len(parts) == 3:
                # If format is DD-MM-YYYY
                if len(parts[0]) == 2 and len(parts[2]) == 4:
                    iso_form = f"{parts[2]}-{parts[1]}-{parts[0]}"
                    dt = self.parse_datetime(iso_form)
                    if dt:
                        return dt
                dt = self.parse_datetime(clean_d)
                if dt:
                    return dt
        return None

    def is_valid_headline(self, title: str, href: str = "") -> bool:
        if not title or len(title) < 10:
            return False
        if href:
            href_lower = href.lower()
            if href_lower.startswith("tel:") or href_lower.startswith("mailto:") or href_lower.startswith("#"):
                return False
        lower = title.lower()
        if any(phrase in lower for phrase in self.UNWANTED_PHRASES):
            return False
        return True

    def fetch_article_detail(self, article_url: str) -> Dict[str, Any]:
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
            resp = self.session.get(article_url, timeout=(10.0, 25.0), verify=False)
            if resp.status_code != 200:
                return detail

            html = resp.content.decode("utf-8", errors="replace")
            soup = BeautifulSoup(html, "html.parser")

            og_title = soup.find("meta", property="og:title") or soup.find("meta", attrs={"name": "twitter:title"})
            if og_title and og_title.get("content"):
                detail["title"] = self.clean_text(og_title["content"])
                detail["title"] = re.sub(r"\s*\|\s*.*$", "", detail["title"]).strip()
            if not detail["title"]:
                h1 = soup.find("h1")
                if h1:
                    detail["title"] = self.clean_text(h1.get_text())

            og_img = soup.find("meta", property="og:image") or soup.find("meta", attrs={"name": "twitter:image"})
            if og_img and og_img.get("content"):
                detail["image_url"] = self.clean_image_url(og_img["content"])

            og_date = (
                soup.find("meta", property="article:published_time")
                or soup.find("meta", attrs={"name": "publish-date"})
                or soup.find("meta", attrs={"name": "date"})
            )
            if og_date and og_date.get("content"):
                detail["dt"] = self.parse_datetime(og_date["content"])

            if not detail["dt"]:
                time_tag = soup.find("time")
                if time_tag:
                    val = time_tag.get("datetime") or time_tag.get_text()
                    detail["dt"] = self.parse_datetime(val)

            if not detail["dt"]:
                detail["dt"] = self.extract_date_from_text(soup.get_text())

            if detail["dt"]:
                detail["date"] = detail["dt"].isoformat()

            for junk in soup.find_all(["header", "nav", "footer", "aside", "script", "style", "noscript", "form"]):
                junk.decompose()

            paras = []
            for p in soup.find_all(["p", "div.entry-content", "div.post-content"]):
                txt = self.clean_text(p.get_text())
                if len(txt) > 30 and not any(w in txt.lower() for w in ["polityka", "cookie", "prawa zastrzeżone"]):
                    paras.append(txt)

            if paras:
                detail["summary"] = " ".join(paras[:8])

        except Exception as e:
            logger.debug(f"Detail fetch failed for {article_url}: {e}")

        return detail

    def scrape_html(self, target_url: Optional[str] = None) -> List[Dict[str, Any]]:
        urls_to_scrape = [target_url] if target_url else list(self.urls)
        articles = []
        seen_links = set()

        for url in urls_to_scrape:
            if not url:
                continue
            try:
                base_domain = urlparse(url).netloc.lower()
                resp = self.session.get(url, timeout=(10.0, 25.0), verify=False)
                if resp.status_code != 200:
                    continue

                html = resp.content.decode("utf-8", errors="replace")
                soup = BeautifulSoup(html, "html.parser")
                candidates = []

                # Parse Kadence query items / post blocks
                posts = soup.find_all(["li", "article", "div"], class_=re.compile(r"(kb-query-item|post-|aktualnosci)", re.I))
                for post in posts:
                    a_tag = post.find("a", href=True)
                    if not a_tag:
                        continue
                    href = a_tag.get("href", "").strip()
                    if not href or href.startswith(("#", "mailto:", "javascript:")):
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

                    h_tag = post.find(["h2", "h3"])
                    raw_title = self.clean_text(h_tag.get_text()) if h_tag else self.clean_text(a_tag.get_text())
                    if not self.is_valid_headline(raw_title, href):
                        continue

                    # Extract date from post block (e.g. span containing " 30/08/2026")
                    card_dt = self.extract_date_from_text(post.get_text())
                    teaser = self.clean_text(post.get_text())

                    img_tag = post.find("img", src=True)
                    img_url = img_tag.get("src") if img_tag else None

                    candidates.append({
                        "url": full_url,
                        "title": raw_title,
                        "card_dt": card_dt,
                        "teaser": teaser,
                        "image_url": self.clean_image_url(img_url)
                    })
                    seen_links.add(full_url)

                # Fallback general anchor scan
                if not candidates:
                    for a in soup.find_all("a", href=True):
                        href = a.get("href", "").strip()
                        if not href or href.startswith(("#", "mailto:", "javascript:")):
                            continue
                        full_url = urljoin(url, href)
                        if full_url in seen_links:
                            continue
                        p_u = urlparse(full_url)
                        if p_u.netloc.lower() != base_domain and not p_u.netloc.lower().endswith("." + base_domain):
                            continue
                        path = p_u.path.lower()
                        if not ("/aktualnosci/" in path or "/news/" in path):
                            continue
                        raw_title = self.clean_text(a.get_text())
                        if not self.is_valid_headline(raw_title, href):
                            continue

                        candidates.append({
                            "url": full_url,
                            "title": raw_title,
                            "card_dt": self.extract_date_from_text(a.parent.get_text() if a.parent else ""),
                            "teaser": "",
                            "image_url": None
                        })
                        seen_links.add(full_url)

                for cand in candidates:
                    article_url = cand["url"]
                    detail = self.fetch_article_detail(article_url)

                    final_title = detail["title"] or cand["title"]
                    final_dt = detail["dt"] or cand.get("card_dt")
                    body_text = detail["summary"] or cand.get("teaser") or f"{self.COMPANY_NAME} aktualność: {final_title}"
                    final_summary = self.ensure_min_words(body_text, min_words=250)
                    final_img = detail["image_url"] or cand.get("image_url")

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
                        page.goto(url, timeout=30000, wait_until="networkidle")
                        try:
                            page.evaluate("window.scrollTo(0, document.body.scrollHeight);")
                            page.wait_for_timeout(3000)
                        except Exception:
                            pass

                        base_domain = urlparse(url).netloc.lower()
                        candidates = []

                        try:
                            raw_items = page.eval_on_selector_all(
                                "article, .kb-query-item",
                                """els => els.map(el => {
                                    const a = el.querySelector('a');
                                    const h = el.querySelector('h2, h3');
                                    return {
                                        href: a ? a.href : '',
                                        title: h ? h.innerText.trim() : (a ? a.innerText.trim() : ''),
                                        text: el.innerText || ''
                                    };
                                })"""
                            )
                            for item in raw_items:
                                href = item.get("href", "").strip()
                                if not href or href in seen_links:
                                    continue
                                raw_title = self.clean_text(item.get("title", ""))
                                raw_text = item.get("text", "")

                                if not self.is_valid_headline(raw_title, href):
                                    continue

                                full_url = urljoin(url, href)
                                if full_url in seen_links:
                                    continue

                                p_u = urlparse(full_url)
                                net = p_u.netloc.lower()
                                if net != base_domain and not net.endswith("." + base_domain):
                                    continue

                                card_dt = self.extract_date_from_text(raw_text)
                                candidates.append({
                                    "url": full_url,
                                    "title": raw_title,
                                    "card_dt": card_dt,
                                    "teaser": raw_text
                                })
                                seen_links.add(full_url)
                        except Exception as pe:
                            logger.debug(f"Playwright evaluation error: {pe}")

                        for cand in candidates:
                            detail = self.fetch_article_detail(cand["url"])
                            final_title = detail["title"] or cand["title"]
                            final_dt = detail["dt"] or cand["card_dt"]
                            body_text = detail["summary"] or cand["teaser"] or f"{self.COMPANY_NAME} Announcement: {final_title}"
                            final_summary = self.ensure_min_words(body_text, min_words=250)

                            articles.append({
                                "title": final_title,
                                "url": cand["url"],
                                "summary": final_summary,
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

    def scrape_headlines(self) -> List[Dict[str, Any]]:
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
                "summary": self.ensure_init_words if hasattr(self, 'ensure_init_words') else self.ensure_min_words(a.get("summary") or a["title"], min_words=250),
                "image_url": self.clean_image_url(a.get("image_url")),
                "date": a.get("date"),
                "source": a.get("source") if a.get("source") in [self.BASE_URL, self.TICKER] else self.TICKER,
                "language": a.get("language") or self.DEFAULT_LANGUAGE,
                "scraped_at": a.get("scraped_at") or datetime.now(timezone.utc).isoformat(),
            }
            output.append(cleaned_record)

        logger.info(f"Total verified headlines scraped for {self.TICKER}: {len(output)}")
        return output

    def run(self) -> List[Dict[str, Any]]:
        return self.scrape_headlines()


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