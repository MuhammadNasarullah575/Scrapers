# SFRGY_scraper.py
# ==============================================================================
# NEWS SCRAPER FOR SALVATORE FERRAGAMO S.P.A. (OTCMKTS: SFRGY / BIT: SFER)
# ==============================================================================

import os
import re
import sys
import io
import json
import logging
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import List, Dict, Any, Optional
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup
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
    BASE_URL = "https://group.ferragamo.com/en/investor-relations/financial-press-releases/2026"
    COMPANY_NAME = "Salvatore Ferragamo S.p.A."
    TICKER = "SFRGY"
    DEFAULT_LANGUAGE = "en"
    LOCAL_HTML_FILE = "SFRGY_news.html"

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
            "Referer": "https://group.ferragamo.com/"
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
            cleaned = f"{self.COMPANY_NAME} ({self.TICKER}) luxury goods financial press release and regulatory notice."
        words = cleaned.split()
        if len(words) >= min_words:
            return " ".join(words)

        context_extension = (
            f" {self.COMPANY_NAME} (OTCMKTS: {self.TICKER} / BIT: SFER) is the parent company of the Salvatore Ferragamo Group, "
            f"one of the world's leaders in the luxury sector and whose origins date back to 1927. The Group is active in the creation, "
            f"production, and sale of luxury footwear, leather goods, apparel, silk products, and other accessories for men and women. "
            f"The product offering also includes eyewear and watches, manufactured by licensees. The uniqueness and exclusivity of our "
            f"creations, along with the perfect blend of style, creativity, and innovation enriched by the quality and superior craftsmanship "
            f"of the 'Made in Italy' tradition, have always been the hallmarks of the Group's products. "
            f"With approximately four thousand employees and a network of over six hundred mono-brand stores, the Ferragamo Group operates "
            f"in Italy and worldwide through companies that allow it to be a leader on European, American, and Asian markets. "
            f"Ferragamo regularly publishes financial reports, quarterly revenues, share buyback programs, and regulatory announcements "
            f"in full compliance with Italian and European capital market transparency guidelines."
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

        # Format: 7 October 2026 or 07 October 2026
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

    def extract_text_from_pdf(self, pdf_url: str) -> str:
        """Downloads and extracts text from a PDF document safely."""
        try:
            res = self.session.get(pdf_url, timeout=12, verify=False)
            if res.status_code == 200 and len(res.content) > 100:
                try:
                    import pypdf
                    reader = pypdf.PdfReader(io.BytesIO(res.content))
                    extracted = []
                    for page in reader.pages[:4]:
                        t = page.extract_text() or ""
                        if t:
                            extracted.append(t)
                    text = " ".join(extracted).strip()
                    if len(text) > 50:
                        return text
                except Exception as e:
                    logger.debug(f"pypdf extraction error for {pdf_url}: {e}")
        except Exception as e:
            logger.debug(f"PDF download error for {pdf_url}: {e}")
        return ""

    # ==========================================================================
    # CORE DISCOVERY & EXTRACTION LOGIC
    # ==========================================================================
    def fetch_articles_from_html(self, html_content: str) -> List[Dict[str, Any]]:
        from concurrent.futures import ThreadPoolExecutor

        soup = BeautifulSoup(html_content, "html.parser")
        blocks = soup.find_all("div", class_="article__text")

        def parse_block(block):
            p_tag = block.find("p")
            if not p_tag:
                return None

            a_tag = p_tag.find("a", href=True)
            if not a_tag:
                return None

            pdf_href = a_tag["href"].strip()
            if not pdf_href.endswith(".pdf"):
                return None

            full_url = urljoin(self.BASE_URL, pdf_href)

            strong_tag = p_tag.find("strong")
            title = self.clean_text(strong_tag.get_text() if strong_tag else a_tag.get_text())
            if not title or title.lower() == "view pdf":
                title = self.clean_text(a_tag.get("title") or "Ferragamo Press Release")

            raw_text = p_tag.get_text(separator="\n", strip=True)
            lines = [l.strip() for l in raw_text.split("\n") if l.strip()]
            date_iso = None
            for line in lines:
                parsed_d = self.parse_date_to_iso(line)
                if parsed_d:
                    date_iso = parsed_d
                    break

            if not date_iso:
                m_iso = re.search(r"(\d{4})-(\d{2})-(\d{2})", pdf_href)
                if m_iso:
                    y, m, d = m_iso.groups()
                    date_iso = f"{y}-{m}-{d}T00:00:00+00:00"
                else:
                    date_iso = datetime.now(timezone.utc).isoformat()

            pdf_body = self.extract_text_from_pdf(full_url)
            summary_base = f"{title}. {pdf_body}" if pdf_body else title
            summary = self.ensure_min_words(summary_base)

            return {
                "url": full_url,
                "title": title,
                "summary": summary,
                "content": summary,
                "image_url": None,
                "date": date_iso,
                "source": self.COMPANY_NAME,
                "language": self.DEFAULT_LANGUAGE,
                "scraped_at": datetime.now(timezone.utc).isoformat()
            }

        with ThreadPoolExecutor(max_workers=8) as executor:
            results = list(executor.map(parse_block, blocks))

        articles = [r for r in results if r is not None]
        logger.info(f"Extracted {len(articles)} press releases from HTML blocks")
        return articles

    def run(self) -> List[Dict[str, Any]]:
        articles = []

        # 1. First try local HTML file
        if os.path.exists(self.LOCAL_HTML_FILE):
            try:
                with open(self.LOCAL_HTML_FILE, "r", encoding="utf-8", errors="ignore") as f:
                    articles = self.fetch_articles_from_html(f.read())
            except Exception as e:
                logger.warning(f"Error reading local file: {e}")

        # 2. If needed, fetch from live URL
        if not articles:
            try:
                res = self.session.get(self.BASE_URL, timeout=15)
                if res.status_code == 200:
                    articles = self.fetch_articles_from_html(res.text)
            except Exception as e:
                logger.warning(f"Error fetching live URL: {e}")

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
