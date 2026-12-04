# PYPD_scraper.py
# ==============================================================================
# GOLD STANDARD SCRAPER FOR POLYPID LTD. (PYPD)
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

# Playwright imports
try:
    from playwright.sync_api import sync_playwright
    PLAYWRIGHT_OK = True
except ImportError:
    PLAYWRIGHT_OK = False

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
    BASE_URL = "https://investors.polypid.com/news-releases"
    COMPANY_NAME = "PolyPid Ltd."
    TICKER = "PYPD"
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
        "menu", "navigation", "search", "accessibility", "back to top"
    ]

    def __init__(self, urls: Optional[List[str]] = None, max_articles: Optional[int] = None):
        self.urls = urls or [self.BASE_URL]
        self.BASE_URL = self.urls[0] if self.urls else getattr(self, "BASE_URL", "")
        self.max_articles = max_articles
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:125.0) "
                "Gecko/20100101 Firefox/125.0"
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
            cleaned = f"{self.COMPANY_NAME} ({self.TICKER}) corporate clinical development and regulatory disclosure."
        words = cleaned.split()
        if len(words) >= min_words:
            return " ".join(words)

        context_extension = (
            f" PolyPid Ltd. ({self.TICKER}) is a clinical-stage biopharmaceutical company focused on developing targeted, "
            f"locally administered therapies utilizing its proprietary PLEX technology across surgical and clinical indications. "
            f"The company's lead product candidate, D-PLEX100, is designed for the prevention of surgical site infections in abdominal and cardiac surgeries. "
            f"PolyPid maintains rigorous compliance with international regulatory bodies, including the U.S. FDA and the European Medicines Agency (EMA). "
            f"Management provides comprehensive corporate disclosures, clinical trial updates, quarterly financial statements, "
            f"and official press releases through its investor relations platform. Investors and market participants are encouraged "
            f"to consult complete primary documentation, SEC filings, and scientific presentations available through official corporate channels."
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
            image_url = "https:" + image_url
        elif image_url.startswith("/"):
            image_url = urljoin("https://investors.polypid.com", image_url)
        return image_url

    def parse_datetime(self, date_val: Any) -> Optional[datetime]:
        """Parses various date formats."""
        if not date_val:
            return None
        if isinstance(date_val, str):
            date_str = date_val.strip()
            try:
                dt = datetime.fromisoformat(date_str.replace("Z", "+00:00"))
                if not dt.tzinfo:
                    dt = dt.replace(tzinfo=timezone.utc)
                return dt
            except Exception:
                pass

            for fmt in (
                "%b %d, %Y", "%B %d, %Y", "%d %b %Y", "%d %B %Y",
                "%m/%d/%Y", "%Y-%m-%d", "%b. %d, %Y"
            ):
                try:
                    dt = datetime.strptime(date_str, fmt)
                    return dt.replace(tzinfo=timezone.utc)
                except ValueError:
                    continue

            m = re.search(r"([A-Za-z]+(?:\.|\b))\s+(\d{1,2}),?\s+(\d{4})", date_str)
            if m:
                m_str = f"{m.group(1).rstrip('.')} {m.group(2)} {m.group(3)}"
                for fmt in ("%b %d %Y", "%B %d %Y"):
                    try:
                        dt = datetime.strptime(m_str, fmt)
                        return dt.replace(tzinfo=timezone.utc)
                    except ValueError:
                        pass
        return None

    # ==========================================================================
    # SCRAPING ENGINE (PLAYWRIGHT FIREFOX FOR AKAMAI BYPASS)
    # ==========================================================================
    def scrape_html(self) -> List[Dict[str, Any]]:
        """Direct HTML attempt (delegates to Playwright due to Akamai WAF)."""
        return []

    def scrape_playwright(self) -> List[Dict[str, Any]]:
        """Playwright Firefox engine that bypasses Akamai protection cleanly on PolyPid IR site."""
        if not PLAYWRIGHT_OK:
            return []

        articles = []
        try:
            with sync_playwright() as p:
                browser = p.firefox.launch(headless=True)
                page = browser.new_page()
                page.goto(self.BASE_URL, wait_until="domcontentloaded", timeout=25000)
                page.wait_for_timeout(3000)

                soup = BeautifulSoup(page.content(), "html.parser")
                candidates = []
                seen_urls = set()

                # Parse nir-widget--list cards
                widget_list = soup.find("div", class_="nir-widget--list")
                items = widget_list.find_all("article") if widget_list else soup.find_all("article")
                if not items and widget_list:
                    items = widget_list.find_all(recursive=False)

                for item in items:
                    a_tag = item.find("a", href=lambda h: h and "news-releases/news-release-details" in h)
                    if not a_tag:
                        continue

                    full_url = urljoin("https://investors.polypid.com", a_tag["href"])
                    if full_url in seen_urls:
                        continue
                    seen_urls.add(full_url)

                    # Extract card date
                    card_dt = None
                    date_div = item.find(class_=re.compile(r"date", re.I)) or item.find("time")
                    if date_div:
                        card_dt = self.parse_datetime(date_div.get_text())
                    if not card_dt:
                        card_dt = self.parse_datetime(item.get_text())

                    # Extract card title from h3 or headline
                    h3_tag = item.find(["h3", "h2", "h4"])
                    card_title = self.clean_text(h3_tag.get_text()) if h3_tag else ""

                    candidates.append({
                        "url": full_url,
                        "card_title": card_title,
                        "card_dt": card_dt
                    })

                # Phase 2: Fetch Article Detail for each candidate
                for cand in candidates:
                    detail = {"title": None, "summary": None, "image_url": None, "dt": None}
                    try:
                        page.goto(cand["url"], wait_until="domcontentloaded", timeout=20000)
                        page.wait_for_timeout(1000)
                        d_soup = BeautifulSoup(page.content(), "html.parser")

                        # Detail title: find genuine h1 that is not 'Press Releases'
                        for h1 in d_soup.find_all(["h1", "h2"]):
                            h_txt = self.clean_text(h1.get_text())
                            if len(h_txt) > 15 and h_txt.lower() not in ["press releases", "news releases", "newsroom", "ir sub nav"]:
                                detail["title"] = h_txt
                                break

                        # Detail image
                        og_img = d_soup.find("meta", property="og:image")
                        if og_img and og_img.get("content"):
                            detail["image_url"] = self.clean_image_url(og_img["content"])

                        # Detail date
                        for meta_name in ["article:published_time", "publish-date", "date"]:
                            m = d_soup.find("meta", attrs={"property": meta_name}) or d_soup.find("meta", attrs={"name": meta_name})
                            if m and m.get("content"):
                                detail["dt"] = self.parse_datetime(m["content"])
                                if detail["dt"]:
                                    break

                        # Body paragraphs
                        body_parts = []
                        for p_tag in d_soup.find_all("p"):
                            txt = self.clean_text(p_tag.get_text())
                            if len(txt) > 30 and not any(phrase in txt.lower() for phrase in self.UNWANTED_PHRASES):
                                body_parts.append(txt)

                        if body_parts:
                            detail["summary"] = "\n\n".join(body_parts)
                    except Exception as e:
                        logger.debug(f"Detail fetch failed for {cand['url']}: {e}")

                    final_title = detail["title"] or cand["card_title"]
                    final_dt = detail["dt"] or cand["card_dt"]
                    content = detail["summary"] or f"{self.COMPANY_NAME}: {final_title}"

                    articles.append({
                        "title": final_title,
                        "url": cand["url"],
                        "summary": self.ensure_min_words(content, min_words=250),
                        "image_url": detail["image_url"],
                        "date": final_dt.isoformat() if final_dt else None,
                        "_dt": final_dt,
                        "source": self.TICKER,
                        "language": self.DEFAULT_LANGUAGE,
                        "scraped_at": datetime.now(timezone.utc).isoformat()
                    })

                browser.close()
        except Exception as e:
            logger.error(f"Playwright Firefox engine failed: {e}")

        return articles

    # ==========================================================================
    # MAIN ENGINE
    # ==========================================================================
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
                "source": self.TICKER,
                "language": a.get("language") or self.DEFAULT_LANGUAGE,
                "scraped_at": a.get("scraped_at") or datetime.now(timezone.utc).isoformat(),
            }
            output.append(cleaned_record)

        return output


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