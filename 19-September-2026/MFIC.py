# MFIC.py - MidCap Financial Investment Corporation (Ticker: MFIC) Scraper

import re
import sys
import logging
from datetime import datetime, timezone, timedelta
from typing import List, Dict, Any, Optional
from urllib.parse import urljoin

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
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


class MFICScraper:
    SITE_NAME = "MidCap Financial Investment Corporation"
    TICKER = "MFIC"
    BASE_URL = "https://www.midcapfinancialic.com"

    # Multi-links support: HTML landing page aur direct URLs
    TARGET_URLS = [
        "https://www.midcapfinancialic.com/#accordion-5fba47792f-item-202cb6632b",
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
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
            "Connection": "keep-alive",
            "Referer": "https://www.midcapfinancialic.com/",
        }

        # Safe Retry Strategy to avoid timeouts and dropped connections
        self.session = requests.Session()
        self.session.headers.update(self.headers)
        retries = Retry(
            total=3,
            backoff_factor=1.5,
            status_forcelist=[429, 500, 502, 503, 504],
            raise_on_status=False,
        )
        adapter = HTTPAdapter(max_retries=retries)
        self.session.mount("https://", adapter)
        self.session.mount("http://", adapter)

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
        """PDF URL milne par usay null/skip karta hai taaki loading time waste na ho."""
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
        """HTML pages se seedha live content parse karta hai bina RSS ke."""
        articles = []
        seen_targets = set()

        for target_url in self.TARGET_URLS:
            if target_url in seen_targets:
                continue
            seen_targets.add(target_url)

            # Agar URL direct PDF ho toh usay turant skip/null kar dein
            if not self.filter_pdf(target_url):
                logger.info(f"Skipping direct PDF target URL to save time: {target_url}")
                continue

            logger.info(f"Direct scraping page: {target_url}")
            try:
                resp = self.session.get(target_url, timeout=(10, 25))
                if resp.status_code != 200:
                    logger.warning(f"Failed to fetch {target_url} (HTTP {resp.status_code})")
                    continue

                soup = BeautifulSoup(resp.text, "html.parser")

                # Containers identify karna (Q4/AEM Drupal standard press release items)
                items = soup.select(
                    "article, .news-item, .press-release, .views-row, "
                    "table tr, div[class*='press-release'], div[class*='media-item'], "
                    "li:has(a[href*='press-releases']), div:has(> h2 a), div:has(> h3 a)"
                )

                if not items:
                    items = soup.find_all("tr") or soup.find_all("article") or soup.find_all("li")

                for item in items:
                    link_tag = item.find("a", href=True) if item.name != "a" else item
                    if not link_tag or not link_tag.has_attr("href"):
                        continue

                    raw_href = link_tag.get("href", "").strip()
                    if not raw_href or raw_href.startswith("#") or "javascript:" in raw_href.lower():
                        continue

                    # Filter out non-article links
                    if any(nav in raw_href.lower() for nav in ["privacy", "terms", "contact", "about", "disclaimer", "cookie"]):
                        continue

                    resolved_url = urljoin(self.BASE_URL, raw_href)

                    # Agar link PDF ho toh drop/null karein
                    final_url = self.filter_pdf(resolved_url)
                    if not final_url:
                        continue

                    title_el = (
                        item.find(["h1", "h2", "h3", "h4", "h5"])
                        or item.find(class_=lambda c: c and "title" in str(c).lower())
                        or link_tag
                    )
                    title = self.clean_text(title_el.get_text())
                    if not title or len(title) < 10:
                        continue

                    if any(nav in title.lower() for nav in ["read more", "view all", "click here", "download"]):
                        continue

                    # Date extraction
                    date_el = (
                        item.find("time")
                        or item.find(class_=lambda c: c and any(k in str(c).lower() for k in ["date", "time", "published"]))
                        or item.find("td", class_=lambda c: c and "date" in str(c).lower())
                    )
                    date_str = date_el.get_text(strip=True) if date_el else ""

                    if not date_str:
                        date_match = re.search(
                            r"\b([A-Za-z]+\s+\d{1,2},?\s+\d{4}|\d{1,2}/\d{1,2}/\d{4}|\d{4}-\d{2}-\d{2})\b",
                            item.get_text(separator=" ")
                        )
                        if date_match:
                            date_str = date_match.group(0)

                    dt = self.parse_date(date_str)
                    pub_date_iso = dt.isoformat() if dt else datetime.now(timezone.utc).isoformat()

                    img_tag = item.find("img", src=True)
                    img_url = urljoin(self.BASE_URL, img_tag["src"]) if img_tag else self.DEFAULT_IMAGE

                    p_tag = item.find("p")
                    summary = self.clean_text(p_tag.get_text()) if p_tag else f"{self.SITE_NAME}: {title}"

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

        logger.info(f"Page extraction complete. Total found: {len(articles)}")
        return articles

    # ========================================================
    # MAIN SCRAPING PIPELINE: scrape_headlines
    # ========================================================
    def scrape_headlines(self) -> List[Dict[str, Any]]:
        """Data deduplication, recency sort aur standard 8 fields schema enforce karta hai."""
        raw_candidates = self.scrape_html_pages()

        seen_urls = set()
        seen_titles = set()
        unique_articles = []

        for art in raw_candidates:
            url_key = (art.get("url") or "").strip().lower()
            title_key = re.sub(r"[^a-zA-Z0-9]", "", art.get("title", "").lower())

            if not url_key or url_key in seen_urls:
                continue
            if not title_key or title_key in seen_titles:
                continue

            seen_urls.add(url_key)
            seen_titles.add(title_key)
            unique_articles.append(art)

        # Newest first sorting
        unique_articles.sort(key=lambda x: x.get("_dt", datetime.min.replace(tzinfo=timezone.utc)), reverse=True)

        filtered = [a for a in unique_articles if self.is_recent(a.get("_dt"))]
        target_count = min(15, self.max_articles)
        if len(filtered) < target_count:
            seen_u = {a["url"] for a in filtered}
            for a in unique_articles:
                if a["url"] not in seen_u:
                    filtered.append(a)
                    seen_u.add(a["url"])
                    if len(filtered) >= target_count:
                        break
        final_list = filtered

        # Standard 8 Schema fields enforce karna[cite: 14]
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
    scraper = MFICScraper(hours_limit=720, max_articles=15)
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