# MHGU.py - Meritage Hospitality Group Inc. (Ticker: MHGU) Investor Relations Scraper

import re
import sys
import logging
from datetime import datetime, timezone, timedelta
from typing import List, Dict, Any, Optional
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup
from dateutil import parser as date_parser

# Windows console encoding UTF-8 fix
if sys.platform == "win32":
    try:
        if sys.stdout and hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
logger = logging.getLogger(__name__)


class MHGUScraper:
    SITE_NAME = "Meritage Hospitality Group Inc."
    TICKER = "MHGU"
    BASE_URL = "https://meritagehospitality.com"

    # Multiple links list support
    TARGET_URLS = [
        "https://meritagehospitality.com/about-us/investor-relations/",
    ]

    DEFAULT_IMAGE = ""

    def __init__(self, hours_limit: int = 720, max_articles: int = 25):
        # 720 hours = 30 days window
        self.hours_limit = hours_limit
        self.max_articles = max_articles
        self.headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            ),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
        }
        self.session = requests.Session()
        self.session.headers.update(self.headers)

    def clean_image_url(self, url: Optional[str]) -> str:
        if not url or not isinstance(url, str):
            return ""
        u = url.strip()
        if not u.startswith("http"):
            return ""
        u_lower = u.lower().split("?")[0].split("#")[0]
        if u_lower.endswith(".ico") or "favicon" in u_lower:
            return ""
        return u

    def clean_text(self, text: Optional[str]) -> str:
        if not text:
            return ""
        text = str(text)
        if "<" in text and ">" in text:
            try:
                text = BeautifulSoup(text, "html.parser").get_text(separator=" ", strip=True)
            except Exception:
                text = re.sub(r"<[^>]+>", " ", text)
        text = text.replace("\xa0", " ").replace("&nbsp;", " ")
        return re.sub(r"\s+", " ", text).strip()

    def filter_pdf(self, url: Optional[str]) -> Optional[str]:
        """PDF format hone par URL ko null karta hai taaki loading time bach sake."""
        if not url:
            return None
        clean_u = url.split("?")[0].split("#")[0].lower()
        if clean_u.endswith(".pdf"):
            return None
        return url

    def parse_date(self, value: Any) -> Optional[datetime]:
        if not value:
            return None
        try:
            val = self.clean_text(str(value))
            tzinfos = {
                "ET": -18000,
                "EDT": -14400,
                "EST": -18000,
                "CST": -21600,
                "CDT": -18000,
            }
            dt = date_parser.parse(val, tzinfos=tzinfos, fuzzy=True)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc)
        except Exception:
            return None

    def is_recent(self, dt: Optional[datetime]) -> bool:
        if not dt:
            return True
        cutoff = datetime.now(timezone.utc) - timedelta(hours=self.hours_limit)
        return dt >= cutoff

    # ========================================================
    # METHOD: DIRECT PAGE HTML SCRAPER (FIRST PRIORITY)
    # ========================================================
    def scrape_html_pages(self) -> List[Dict[str, Any]]:
        """HTML pages se seedha live content aur links parse karta hai bina RSS ke."""
        articles = []

        for target_url in self.TARGET_URLS:
            logger.info(f"Direct scraping page: {target_url}")
            try:
                resp = self.session.get(target_url, timeout=15)
                if resp.status_code != 200:
                    logger.warning(f"Failed to fetch {target_url} (HTTP {resp.status_code})")
                    continue

                soup = BeautifulSoup(resp.text, "html.parser")

                # Investor Relations content blocks aur news containers
                elements = soup.select(
                    "article, .news-item, .post, .elementor-widget-wrap, "
                    ".elementor-widget-container, div[class*='investor'], "
                    "div[class*='financial'], div[class*='report']"
                )

                for block in elements:
                    # Heading tag identify karna
                    heading_tag = block.find(["h2", "h3", "h4", "h5"])
                    link_tag = block.find("a", href=True)

                    if not heading_tag and not link_tag:
                        continue

                    title_source = heading_tag or link_tag
                    title = self.clean_text(title_source.get_text())

                    if not title or len(title) < 10:
                        continue

                    # Irrelevant general navigation links filter karna
                    if any(nav in title.lower() for nav in ["navigation", "menu", "quick links", "privacy policy", "terms of use", "contact"]):
                        continue

                    raw_href = link_tag["href"].strip() if link_tag else target_url
                    resolved_url = urljoin(self.BASE_URL, raw_href)

                    # Agar link PDF hai toh null kar dein
                    final_url = self.filter_pdf(resolved_url)
                    if not final_url:
                        continue

                    # Summary nikalna
                    p_tag = block.find("p")
                    summary = self.clean_text(p_tag.get_text()) if p_tag else f"{self.SITE_NAME}: {title}"

                    # Date nikalna
                    date_tag = block.find("time") or block.find(class_=lambda c: c and "date" in str(c).lower())
                    date_str = date_tag.get_text(strip=True) if date_tag else ""

                    if not date_str:
                        date_match = re.search(r"\b(19\d\d|20\d\d)\b", title + " " + summary)
                        if date_match:
                            date_str = date_match.group(0)

                    dt = self.parse_date(date_str)
                    pub_date_iso = dt.isoformat() if dt else datetime.now(timezone.utc).isoformat()

                    # Image URL extraction
                    img_tag = block.find("img", src=True)
                    img_url = urljoin(self.BASE_URL, img_tag["src"]) if img_tag else self.DEFAULT_IMAGE

                    articles.append({
                        "url": final_url,
                        "title": title,
                        "summary": summary,
                        "image_url": self.clean_image_url(img_url),
                        "date": pub_date_iso,
                        "source": self.TICKER,
                        "language": "en",
                        "scraped_at": datetime.now(timezone.utc).isoformat(),
                        "_dt": dt or datetime.min.replace(tzinfo=timezone.utc),
                    })

            except Exception as e:
                logger.error(f"Error scraping {target_url}: {e}")

        logger.info(f"Page extraction complete. Found {len(articles)} raw items.")
        return articles

    # ========================================================
    # MAIN SCRAPING PIPELINE: scrape_headlines
    # ========================================================
    def scrape_headlines(self) -> List[Dict[str, Any]]:
        """Data ko deduplicate, sort aur standard schema me convert karta hai."""
        raw_candidates = self.scrape_html_pages()

        # Deduplication check
        seen_urls = set()
        seen_titles = set()
        unique_articles = []

        for art in raw_candidates:
            url_key = (art.get("url") or "").strip().lower()
            title_key = re.sub(r"[^a-zA-Z0-9]", "", art.get("title", "").lower())

            if not title_key or title_key in seen_titles:
                continue
            if url_key in seen_urls and url_key != self.TARGET_URLS[0].lower():
                continue

            seen_titles.add(title_key)
            if url_key != self.TARGET_URLS[0].lower():
                seen_urls.add(url_key)
            unique_articles.append(art)

        # Sort newest first
        unique_articles.sort(key=lambda x: x.get("_dt", datetime.min.replace(tzinfo=timezone.utc)), reverse=True)

        # Recency filter apply karna
        filtered = [a for a in unique_articles if self.is_recent(a.get("_dt"))]
        target_count = min(10, self.max_articles)
        if len(filtered) < target_count:
            seen_u = {a["title"] for a in filtered}
            for a in unique_articles:
                if a["title"] not in seen_u:
                    filtered.append(a)
                    seen_u.add(a["title"])
                    if len(filtered) >= target_count:
                        break
        final_list = filtered

        # Standard 8 schema fields enforce karna
        output = []
        for a in final_list[: self.max_articles]:
            cleaned_record = {
                "url": a["url"],
                "title": a["title"],
                "summary": a.get("summary") or a["title"],
                "image_url": a.get("image_url") or "",
                "date": a.get("date") or datetime.now(timezone.utc).isoformat(),
                "source": self.TICKER,
                "language": a.get("language") or "en",
                "scraped_at": a.get("scraped_at") or datetime.now(timezone.utc).isoformat(),
            }
            output.append(cleaned_record)

        return output


if __name__ == "__main__":
    scraper = MHGUScraper(hours_limit=720, max_articles=15)
    results = scraper.scrape_headlines()

    print("\n" + "=" * 80)
    print(f"TERMINAL SCRAPING RESULTS: {scraper.SITE_NAME} ({scraper.TICKER})")
    print(f"Total Unique Items Found: {len(results)}")
    print("=" * 80)

    for i, article in enumerate(results, 1):
        print(f"\n[{i}]")
        print("URL        :", article.get("url"))
        print("TITLE      :", article.get("title"))
        print("SUMMARY    :", article.get("summary"))
        print("IMAGE_URL  :", article.get("image_url"))
        print("DATE       :", article.get("date"))
        print("SOURCE     :", article.get("source"))
        print("LANGUAGE   :", article.get("language"))
        print("SCRAPED_AT :", article.get("scraped_at"))