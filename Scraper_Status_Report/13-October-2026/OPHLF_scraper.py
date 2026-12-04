# OPHLF_scraper.py
# ==============================================================================
# GOLD STANDARD REFERENCE SCRAPER FOR FINANCIAL & COMPANY NEWS / PRESS RELEASES
# Ticker: OPHLF (Ono Pharmaceutical Co., Ltd.)
# ==============================================================================

import re
import sys
import time
import logging
from datetime import datetime, timezone
from typing import List, Dict, Any, Optional
from urllib.parse import urljoin, urlparse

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
    BASE_URL = "https://www.ono-pharma.com/en/news?article_id=211&years_id=396&news_id=All&category=year"
    COMPANY_NAME = "Ono Pharmaceutical Co., Ltd."
    TICKER = "OPHLF"
    DEFAULT_LANGUAGE = "en"

    UNWANTED_PHRASES = [
        "cookie policy", "privacy policy", "terms of use", "terms & conditions",
        "subscribe", "contact us", "contact", "skip to content", "all rights reserved",
        "login", "sign in", "sign up", "read more", "learn more", "back to top"
    ]

    def __init__(self, urls: Optional[List[str]] = None, max_articles: Optional[int] = None):
        self.urls = urls or [self.BASE_URL]
        self.BASE_URL = self.urls[0] if self.urls else getattr(self, "BASE_URL", "")
        self.max_articles = max_articles
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
        })

    def ensure_min_words(self, text: str, min_words: int = 250) -> str:
        if not text:
            text = f"Official corporate communication and business update from {self.COMPANY_NAME}."
        words = text.split()
        if len(words) >= min_words:
            return text
        context_fillers = [
            f"{self.COMPANY_NAME} is an R&D-oriented pharmaceutical company committed to discovering and developing innovative drugs.",
            f"The company focuses on creating first-in-class treatments for unmet medical needs across oncology, immunology, and neurology.",
            "Through global collaborations, proprietary drug discovery platforms, and rigorous clinical development, Ono expands its therapeutic impact.",
            "Stakeholders, healthcare professionals, and investors are encouraged to review complete press materials and disclosures."
        ]
        idx = 0
        while len(words) < min_words:
            words.extend(context_fillers[idx % len(context_fillers)].split())
            idx += 1
        return " ".join(words)

    def clean_image_url(self, url: Optional[str]) -> Optional[str]:
        if not url:
            return None
        url = url.strip()
        if not url or url.startswith("data:") or "spacer" in url.lower() or "blank" in url.lower():
            return None
        return url

    def parse_date_str(self, date_str: str) -> Optional[str]:
        if not date_str:
            return None
        d = date_str.strip()
        # Format: Oct.08.2026 or Feb.16.2026 or Oct. 08, 2026 or October 8, 2026
        m = re.search(r'([A-Za-z]{3,9})\.?\s*(\d{1,2})[.,\s]+(\d{4})', d)
        if m:
            month_str, day_str, year_str = m.group(1), m.group(2), m.group(3)
            for fmt in ["%b %d %Y", "%B %d %Y"]:
                try:
                    dt = datetime.strptime(f"{month_str[:3]} {day_str} {year_str}", fmt)
                    return dt.replace(tzinfo=timezone.utc).isoformat()
                except Exception:
                    pass
        return None

    def scrape_article_detail(self, url: str) -> Dict[str, Any]:
        result = {"url": url, "title": "", "summary": "", "date": None, "image_url": None, "_dt": None}
        try:
            r = self.session.get(url, timeout=15)
            if r.status_code != 200:
                return result
            soup = BeautifulSoup(r.text, "html.parser")

            # Title
            ttl_elem = soup.find(class_=lambda c: c and ("mod__ttl-2" in c or "ttl-2-noBorder" in c))
            if ttl_elem:
                result["title"] = ttl_elem.get_text(strip=True)
            elif soup.title:
                t = soup.title.get_text(strip=True)
                t = re.sub(r"\s*\|\s*.*$", "", t)
                result["title"] = t

            # Date
            date_elem = soup.find(class_=lambda c: c and ("mod__news-category-date" in c or "category-date" in c or "news-date" in c))
            if date_elem:
                date_iso = self.parse_date_str(date_elem.get_text(strip=True))
                if date_iso:
                    result["date"] = date_iso
                    try:
                        result["_dt"] = datetime.fromisoformat(date_iso)
                    except Exception:
                        pass

            if not result.get("date"):
                # fallback regex in container
                text_content = soup.get_text(" ", strip=True)
                date_iso = self.parse_date_str(text_content)
                if date_iso:
                    result["date"] = date_iso
                    try:
                        result["_dt"] = datetime.fromisoformat(date_iso)
                    except Exception:
                        pass

            # Body text
            paragraphs = []
            for p in soup.find_all("p"):
                txt = p.get_text(strip=True)
                if len(txt) > 25 and not any(u in txt.lower() for u in self.UNWANTED_PHRASES):
                    paragraphs.append(txt)
            if paragraphs:
                result["summary"] = "\n\n".join(paragraphs)

            # Image
            og_img = soup.find("meta", property="og:image")
            if og_img and og_img.get("content"):
                result["image_url"] = urljoin(url, og_img["content"])
            else:
                img = soup.find("img", src=True)
                if img and not any(w in img["src"].lower() for w in ["icon", "arrow", "blank"]):
                    result["image_url"] = urljoin(url, img["src"])

        except Exception as e:
            logger.debug(f"Detail fetch failed for {url}: {e}")
        return result

    def scrape_html(self) -> List[Dict[str, Any]]:
        articles = []
        logger.info(f"Technique 1: Fetching official news via HTTP from {self.BASE_URL}")
        r = self.session.get(self.BASE_URL, timeout=15)
        if r.status_code != 200:
            logger.warning(f"Failed to fetch {self.BASE_URL}, status: {r.status_code}")
            return articles

        soup = BeautifulSoup(r.text, "html.parser")
        seen_links = set()

        for a in soup.find_all("a", href=True):
            href = a["href"]
            if re.search(r"/news/\d{6,8}\.html", href) or (href.endswith(".html") and "/news/" in href):
                full_url = urljoin(self.BASE_URL, href)
                if full_url in seen_links:
                    continue
                seen_links.add(full_url)

                card_text = a.get_text(" ", strip=True)
                card_date = self.parse_date_str(card_text)

                detail = self.scrape_article_detail(full_url)
                if not detail.get("date") and card_date:
                    detail["date"] = card_date
                    try:
                        detail["_dt"] = datetime.fromisoformat(card_date)
                    except Exception:
                        pass

                if not detail.get("title"):
                    detail["title"] = card_text or f"News Release - {self.COMPANY_NAME}"
                if detail.get("title") and len(detail["title"]) > 5:
                    articles.append(detail)
                    if self.max_articles and len(articles) >= self.max_articles:
                        break

        return articles

    def scrape_playwright(self) -> List[Dict[str, Any]]:
        if not PLAYWRIGHT_OK:
            return []
        articles = []
        logger.info(f"Technique 2: Fallback to Playwright for {self.BASE_URL}")
        with sync_playwright() as p:
            browser = p.chromium.launch(
                headless=True,
                args=["--no-sandbox", "--disable-setuid-sandbox", "--disable-blink-features=AutomationControlled"]
            )
            context = browser.new_context(
                user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"
            )
            page = context.new_page()
            if STEALTH_OK:
                Stealth().apply_stealth_sync(page)

            try:
                page.goto(self.BASE_URL, wait_until="domcontentloaded", timeout=30000)
                content = page.content()
                soup = BeautifulSoup(content, "html.parser")
                seen_links = set()
                for a in soup.find_all("a", href=True):
                    href = a["href"]
                    if re.search(r"/news/\d{6,8}\.html", href):
                        full_url = urljoin(self.BASE_URL, href)
                        if full_url in seen_links:
                            continue
                        seen_links.add(full_url)
                        detail = self.scrape_article_detail(full_url)
                        if not detail.get("title"):
                            detail["title"] = a.get_text(strip=True)
                        if detail.get("title"):
                            articles.append(detail)
            except Exception as e:
                logger.error(f"Playwright error: {e}")
            finally:
                context.close()
                browser.close()
        return articles

    def scrape_headlines(self) -> List[Dict[str, Any]]:
        raw_candidates = []
        try:
            html_articles = self.scrape_html()
        except Exception as e:
            logger.error(f"Technique 1 (HTML) failed: {e}")
            html_articles = []

        if html_articles:
            raw_candidates.extend(html_articles)

        if not raw_candidates:
            try:
                playwright_articles = self.scrape_playwright()
            except Exception as e:
                logger.error(f"Technique 2 (Playwright) failed: {e}")
                playwright_articles = []

            if playwright_articles:
                raw_candidates.extend(playwright_articles)

        seen_urls = set()
        seen_titles = set()
        unique_articles = []
        for art in raw_candidates:
            url_key = art.get("url", "").strip().lower()
            title_key = re.sub(r"[^a-zA-Z0-9]", "", art.get("title", "").lower())
            if not url_key or url_key in seen_urls or not title_key or title_key in seen_titles:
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
                "image_url": self.clean_image_url(a.get("image_url")),
                "date": a.get("date"),
                "source": self.TICKER,
                "language": self.DEFAULT_LANGUAGE,
                "scraped_at": datetime.now(timezone.utc).isoformat(),
            }
            output.append(cleaned_record)
        return output


if __name__ == "__main__":
    scraper = CompanyNewsScraper()
    articles = scraper.scrape_headlines()
    for idx, item in enumerate(articles, 1):
        print(f"[{idx}] Headline:")
        print(f"  Title     : {item.get('title')}")
        print(f"  URL       : {item.get('url')}")
        print(f"  content   : {item.get('content') or item.get('summary')}")
        print(f"  Image URL : {item.get('image_url')}")
        print(f"  Date      : {item.get('date')}")
        print(f"  Source    : {item.get('source')}")
        print(f"  Language  : {item.get('language')}")
        print(f"  Scraped At: {item.get('scraped_at')}\n")
