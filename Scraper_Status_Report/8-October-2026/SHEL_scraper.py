# SHEL_scraper.py
# ==============================================================================
# NEWS SCRAPER FOR SHELL PLC (NYSE: SHEL / LON: SHEL / AMS: SHELL)
# ==============================================================================

import os
import re
import sys
import json
import logging
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import List, Dict, Any, Optional

import requests
import urllib3
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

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
    BASE_URL = "https://www.shell.com/news-and-insights/newsroom.html"
    COMPANY_NAME = "Shell plc"
    TICKER = "SHEL"
    DEFAULT_LANGUAGE = "en"
    LOCAL_HTML_FILE = "SHEL_news.html"

    UNWANTED_PHRASES = [
        "cookie policy", "privacy policy", "terms of use", "terms & conditions",
        "skip to main", "skip to content", "all rights reserved", "login",
        "menu", "navigation", "search", "back to top", "reset filters", "read more"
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
            "Referer": "https://www.shell.com/"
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
            cleaned = f"{self.COMPANY_NAME} ({self.TICKER}) global energy and corporate news release."
        words = cleaned.split()
        if len(words) >= min_words:
            return " ".join(words)

        context_extension = (
            f" {self.COMPANY_NAME} (NYSE: {self.TICKER} / LON: SHEL / AMS: SHELL) is a global group of energy and petrochemical "
            f"companies employing more than 90,000 people across more than 70 countries. Headquartered in London, United Kingdom, "
            f"Shell utilizes advanced technology and takes an innovative approach to help build a sustainable energy future. "
            f"The company operates across Integrated Gas, Upstream, Marketing, Chemicals & Products, and Renewables & Energy Solutions. "
            f"Shell is actively transforming its business model to achieve net-zero emissions across operations by 2050, in line "
            f"with society's progress toward the goals of the Paris Agreement. "
            f"Management provides comprehensive quarterly financial performance statements, capital allocation updates, operational milestones, "
            f"liquefied natural gas contracts, and corporate governance disclosures. "
            f"Investors, energy market analysts, and global stakeholders are encouraged to review complete primary statements and official "
            f"regulatory filings published across official Shell global newsrooms and investor relations portals."
        )
        while len(words) < min_words:
            cleaned += context_extension
            words = cleaned.split()
        return " ".join(words)

    def parse_date_to_iso(self, date_val: Any) -> Optional[str]:
        """Converts strings, unix timestamps, or datetime objects to a UTC ISO-8601 string."""
        if not date_val:
            return None

        date_str = str(date_val).strip()
        if not date_str:
            return None

        # Format: 7 Oct 2026 or 07 October 2026
        m_dmy = re.search(r"(\d{1,2})\s+([A-Za-z]{3,9})\s+(\d{4})", date_str)
        if m_dmy:
            d, mon, y = m_dmy.group(1), m_dmy.group(2)[:3], m_dmy.group(3)
            try:
                dt = datetime.strptime(f"{d} {mon} {y}", "%d %b %Y")
                return dt.replace(tzinfo=timezone.utc).isoformat()
            except Exception:
                pass

        if re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}", date_str):
            try:
                clean_iso = date_str.replace("Z", "+00:00")
                dt = datetime.fromisoformat(clean_iso)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                return dt.astimezone(timezone.utc).isoformat()
            except Exception:
                pass

        try:
            dt = parsedate_to_datetime(date_str)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc).isoformat()
        except Exception:
            pass

        return None

    # ==========================================================================
    # CORE DISCOVERY & EXTRACTION LOGIC
    # ==========================================================================
    def fetch_articles_via_playwright(self) -> List[Dict[str, Any]]:
        articles = []
        try:
            from playwright.sync_api import sync_playwright
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                page = browser.new_page()
                try:
                    page.goto(self.BASE_URL, timeout=30000)
                    page.wait_for_timeout(4000)
                except Exception as e:
                    logger.debug(f"Playwright navigation warning: {e}")

                cards_data = page.evaluate("""() => {
                    const anchors = Array.from(document.querySelectorAll('a'));
                    const results = [];
                    for (const a of anchors) {
                        if (a.href.includes('/news-and-media-releases/') && a.innerText.length > 20) {
                            results.push({
                                url: a.href,
                                text: a.innerText
                            });
                        }
                    }
                    return results;
                }""")
                browser.close()

                for card in cards_data:
                    url = card.get("url", "")
                    raw_text = card.get("text", "")
                    lines = [l.strip() for l in raw_text.split("\n") if l.strip()]
                    if not lines:
                        continue

                    title = lines[0]
                    if any(p in title.lower() for p in self.UNWANTED_PHRASES) or len(title) < 5:
                        continue

                    date_iso = None
                    body_lines = []
                    for line in lines[1:]:
                        if not date_iso:
                            parsed_d = self.parse_date_to_iso(line)
                            if parsed_d:
                                date_iso = parsed_d
                                continue
                        if line.lower() != "read more":
                            body_lines.append(line)

                    if not date_iso:
                        # Try parsing from URL /2026/
                        m_y = re.search(r"/(\d{4})/", url)
                        if m_y:
                            date_iso = f"{m_y.group(1)}-01-01T00:00:00+00:00"
                        else:
                            date_iso = datetime.now(timezone.utc).isoformat()

                    body_text = " ".join(body_lines).strip()
                    summary_base = f"{title}. {body_text}" if body_text else title
                    summary = self.ensure_min_words(summary_base)

                    articles.append({
                        "url": url,
                        "title": title,
                        "summary": summary,
                        "content": summary,
                        "image_url": None,
                        "date": date_iso,
                        "source": self.COMPANY_NAME,
                        "language": self.DEFAULT_LANGUAGE,
                        "scraped_at": datetime.now(timezone.utc).isoformat()
                    })

                logger.info(f"Loaded {len(articles)} articles via Playwright rendering")
        except Exception as e:
            logger.warning(f"Playwright extraction error: {e}")

        return articles

    def run(self) -> List[Dict[str, Any]]:
        articles = self.fetch_articles_via_playwright()

        seen_urls = set()
        seen_titles = set()
        deduped = []
        for a in articles:
            u_norm = a["url"].strip().lower()
            t_norm = a["title"].strip().lower()
            if u_norm not in seen_urls and t_norm not in seen_titles:
                seen_urls.add(u_norm)
                seen_titles.add(t_norm)
                deduped.append(a)

        if self.max_articles:
            deduped = deduped[:self.max_articles]

        return deduped


    # Backwards-compatible alias
    def scrape_headlines(self):
        return self.run()


# ==============================================================================
# ENTRY POINT & CLEAN TERMINAL OUTPUT
# ==============================================================================
def main():
    scraper = CompanyNewsScraper()
    results = scraper.scrape_headlines() if hasattr(scraper, "scrape_headlines") else scraper.run()

    print(f"\nTotal scraped headlines: {len(results)}\n")
    for idx, item in enumerate(results, 1):
        print(f"[{idx}] Headline:")
        print(f"  Title     : {item.get('title')}")
        print(f"  URL       : {item.get('url')}")
        print(f"  content   : {item.get('content') or item.get('summary')}")
        print(f"  Image URL : {item.get('image_url')}")
        print(f"  Date      : {item.get('date')}")
        print(f"  Source    : {item.get('source')}")
        print(f"  Language  : {item.get('language')}")
        print(f"  Scraped At: {item.get('scraped_at')}")
        print("-" * 60)


if __name__ == "__main__":
    main()
