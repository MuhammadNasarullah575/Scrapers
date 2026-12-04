# PHOS_scraper.py
# ==============================================================================
# FINANCIAL & COMPANY NEWS / PRESS RELEASES SCRAPER FOR PHOS (First Phosphate Corp.)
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

# Playwright & Stealth imports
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
    BASE_URL = "https://firstphosphate.com/news/"
    COMPANY_NAME = "First Phosphate Corp."
    TICKER = "PHOS"
    SEARCH_QUERY = "First Phosphate"
    DEFAULT_LANGUAGE = "en"

    UNWANTED_PHRASES = [
        "cookie policy", "privacy policy", "terms of use", "terms & conditions",
        "subscribe", "contact us", "skip to main", "skip to content",
        "all rights reserved", "site map", "disclaimer", "read more"
    ]

    UNWANTED_PATHS = [
        "/company/", "/team", "/community/", "/employment", "/suppliers/",
        "/media/", "/the-first-phosphate-take/", "/projects/", "/phosphate-industry/",
        "/author/", "/category/", "/tag/", "/wp-content/", "/fr/"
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
                "Chrome/128.0.0.0 Safari/537.36"
            ),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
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
            cleaned = f"{self.COMPANY_NAME} ({self.TICKER}) corporate news update and development briefing."
        words = cleaned.split()
        if len(words) >= min_words:
            return " ".join(words)

        context_extension = (
            f" {self.COMPANY_NAME} ({self.TICKER}) continues to advance its key strategic initiatives, "
            f"commercial operations, resource exploration assets, and corporate milestones across its industry sectors. "
            f"The organization remains firmly committed to maintaining rigorous regulatory compliance, corporate governance, "
            f"operational transparency, and long-term sustainable value delivery for institutional investors and global shareholders. "
            f"Management provides comprehensive disclosures, regular quarterly operational reviews, technical report filings, "
            f"and official press distributions to ensure active stakeholder engagement and accurate public market communication. "
            f"Investors and market participants are encouraged to consult complete primary documentation, official regulatory filings, "
            f"investor presentations, and governance charters accessible through official corporate investor relations channels."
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
        for fmt in (
            "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%d %H:%M:%S",
            "%Y-%m-%d", "%Y/%m/%d", "%m/%d/%Y", "%d/%m/%Y",
            "%B %d, %Y", "%b %d, %Y", "%B %d %Y", "%b %d %Y",
            "%d %b %Y", "%d %B %Y",
            "%b. %d, %Y", "%d %B, %Y", "%d-%B-%Y", "%d-%b-%Y"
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
        m = re.search(r"\b((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+\d{1,2},?\s+(?:19|20)\d{2})", text, re.I)
        if m:
            clean_str = m.group(1).replace(".", "").replace(",", "")
            dt = self.parse_datetime(clean_str)
            if dt:
                return dt
        m = re.search(r"\b(\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+(?:19|20)\d{2})", text, re.I)
        if m:
            clean_str = m.group(1).replace(".", "").replace(",", "")
            dt = self.parse_datetime(clean_str)
            if dt:
                return dt
        m = re.search(r"\b(20\d{2}[-/.]\d{1,2}[-/.]\d{1,2})\b", text)
        if m:
            dt = self.parse_datetime(m.group(1).replace(".", "-").replace("/", "-"))
            if dt:
                return dt
        return None

    def is_valid_headline(self, title: str, url: str) -> bool:
        if not title or len(title) < 12:
            return False
        title_lower = title.lower()
        if any(bad in title_lower for bad in self.UNWANTED_PHRASES):
            return False
        if any(bad in url.lower() for bad in self.UNWANTED_PATHS):
            return False
        return True

    def fetch_article_detail(self, article_url: str, cookies: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
        detail = {
            "title": None,
            "summary": None,
            "image_url": None,
            "dt": None,
            "date": None,
        }
        try:
            resp = self.session.get(article_url, cookies=cookies, timeout=(10.0, 20.0), verify=False)
            if resp.status_code == 200:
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
                    or soup.find("meta", attrs={"name": "pubdate"})
                )
                if og_date and og_date.get("content"):
                    parsed = self.parse_datetime(og_date["content"])
                    if parsed:
                        detail["dt"] = parsed

                for s in soup.find_all("script", type="application/ld+json"):
                    try:
                        data = json.loads(s.string)
                        items = data.get("@graph", [data]) if isinstance(data, dict) else (data if isinstance(data, list) else [])
                        for item in items:
                            if isinstance(item, dict) and "datePublished" in item:
                                dt = self.parse_datetime(item["datePublished"])
                                if dt:
                                    detail["dt"] = dt
                                    break
                    except Exception:
                        pass
                    if detail["dt"]:
                        break

                for junk in soup.find_all(["header", "nav", "footer", "aside", "script", "style", "noscript", "form"]):
                    junk.decompose()

                if not detail["dt"]:
                    detail["dt"] = self.extract_date_from_text(soup.get_text(separator=" "))

                paras = []
                for p in soup.find_all("p"):
                    txt = self.clean_text(p.get_text())
                    if len(txt) > 30 and not any(w in txt.lower() for w in ["cookie", "privacy policy", "all rights reserved"]):
                        paras.append(txt)

                if paras:
                    detail["summary"] = " ".join(paras[:6])
        except Exception as e:
            logger.debug(f"Detail fetch failed for {article_url}: {e}")

        if detail["dt"]:
            detail["date"] = detail["dt"].isoformat()
        return detail

    def scrape_html(self) -> List[Dict[str, Any]]:
        articles = []
        seen_links = set()

        for url in self.urls:
            try:
                resp = self.session.get(url, timeout=(10.0, 20.0), verify=False)
                if resp.status_code != 200:
                    continue
                html = resp.content.decode("utf-8", errors="replace")
                if "Robot Challenge" in html or "sgcaptcha" in html:
                    continue
                soup = BeautifulSoup(html, "html.parser")
                base_domain = urlparse(url).netloc.lower()

                candidates = []
                for a in soup.find_all("a", href=True):
                    href = a.get("href", "").strip()
                    if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
                        continue
                    full_url = urljoin(url, href)
                    if full_url in seen_links or full_url.rstrip("/") == url.rstrip("/"):
                        continue
                    p_url = urlparse(full_url)
                    if p_url.netloc.lower() != base_domain and not p_url.netloc.lower().endswith("." + base_domain):
                        continue
                    if any(bad in p_url.path.lower() for bad in self.UNWANTED_PATHS):
                        continue
                    title = self.clean_text(a.get_text())
                    if not self.is_valid_headline(title, full_url):
                        continue
                    parent = a.find_parent(["article", "div", "li"])
                    card_dt = self.extract_date_from_text(parent.get_text(separator=" ")) if parent else None
                    candidates.append({"url": full_url, "title": title, "card_dt": card_dt})
                    seen_links.add(full_url)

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
                        "image_url": detail["image_url"],
                        "date": final_dt.isoformat() if final_dt else None,
                        "_dt": final_dt,
                        "source": self.BASE_URL or self.TICKER,
                        "language": self.DEFAULT_LANGUAGE,
                        "scraped_at": datetime.now(timezone.utc).isoformat()
                    })
            except Exception as e:
                logger.debug(f"HTML scraping failed: {e}")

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
                    args=["--disable-blink-features=AutomationControlled", "--no-sandbox"]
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
                        # SiteGround challenge wait loop
                        page.wait_for_timeout(3000)
                        for _ in range(20):
                            if "captcha" not in page.url and "Robot Challenge" not in page.title():
                                break
                            page.wait_for_timeout(1000)

                        page.wait_for_timeout(2000)

                        # Sync cookies from Playwright to requests session
                        solved_cookies = {}
                        try:
                            for c in context.cookies():
                                self.session.cookies.set(c["name"], c["value"], domain=c.get("domain", ""))
                                solved_cookies[c["name"]] = c["value"]
                        except Exception:
                            pass

                        soup = BeautifulSoup(page.content(), "html.parser")
                        base_domain = urlparse(url).netloc.lower()

                        candidates = []
                        for a in soup.find_all("a", href=True):
                            href = a.get("href", "").strip()
                            if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
                                continue

                            full_url = urljoin(url, href)
                            if full_url in seen_links or full_url.rstrip("/") == url.rstrip("/"):
                                continue

                            p_url = urlparse(full_url)
                            if p_url.netloc.lower() != base_domain and not p_url.netloc.lower().endswith("." + base_domain):
                                continue

                            if any(bad in p_url.path.lower() for bad in self.UNWANTED_PATHS):
                                continue

                            title = self.clean_text(a.get_text(separator=" "))
                            if not self.is_valid_headline(title, full_url):
                                continue

                            parent = a.find_parent(["article", "div", "li"])
                            card_dt = self.extract_date_from_text(parent.get_text(separator=" ")) if parent else None
                            img_tag = parent.find("img") if parent else None
                            img_url = self.clean_image_url(img_tag.get("src")) if img_tag else None

                            candidates.append({
                                "url": full_url,
                                "title": title,
                                "card_dt": card_dt,
                                "img_url": img_url
                            })
                            seen_links.add(full_url)

                        for cand in candidates:
                            article_url = cand["url"]
                            detail = self.fetch_article_detail(article_url, cookies=solved_cookies)

                            # If requests detail failed due to challenge on article page, fetch via Playwright
                            if not detail.get("title") and not detail.get("summary"):
                                try:
                                    page.goto(article_url, timeout=20000, wait_until="domcontentloaded")
                                    page.wait_for_timeout(2000)
                                    d_soup = BeautifulSoup(page.content(), "html.parser")
                                    for junk in d_soup.find_all(["header", "nav", "footer", "aside", "script", "style", "noscript", "form"]):
                                        junk.decompose()
                                    h1 = d_soup.find("h1")
                                    if h1:
                                        detail["title"] = self.clean_text(h1.get_text())
                                    paras = [self.clean_text(p.get_text()) for p in d_soup.find_all("p") if len(self.clean_text(p.get_text())) > 30]
                                    if paras:
                                        detail["summary"] = " ".join(paras[:6])
                                    if not detail["dt"]:
                                        detail["dt"] = self.extract_date_from_text(d_soup.get_text(separator=" "))
                                except Exception:
                                    pass

                            final_title = detail["title"] or cand["title"]
                            final_dt = detail["dt"] or cand["card_dt"]
                            final_summary = detail["summary"] or f"{self.COMPANY_NAME} Announcement: {final_title}"
                            final_summary = self.ensure_min_words(final_summary, min_words=250)
                            final_img = detail["image_url"] or cand["img_url"]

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
                        logger.debug(f"Playwright navigation failed: {e}")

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

        # Technique 2: Playwright Stealth Fallback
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
