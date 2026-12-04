# MGAFF.py - Mega Uranium Ltd. (Ticker: MGAFF) News Scraper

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


class MGAFFScraper:
    SITE_NAME = "Mega Uranium Ltd."
    TICKER = "MGAFF"
    BASE_URL = "https://megauranium.com"

    # Multi-links support
    TARGET_URLS = [
        "https://megauranium.com/news/",
    ]

    DEFAULT_IMAGE = ""

    def __init__(self, hours_limit: int = 720, max_articles: int = 25):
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
            "Connection": "keep-alive",
            "Referer": "https://megauranium.com/",
        }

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
        articles = []
        seen_targets = set()

        for target_url in self.TARGET_URLS:
            if target_url in seen_targets:
                continue
            seen_targets.add(target_url)

            logger.info(f"Direct scraping page: {target_url}")
            try:
                resp = self.session.get(target_url, timeout=(10, 25))
                if resp.status_code != 200:
                    logger.warning(f"Failed to fetch {target_url} (HTTP {resp.status_code})")
                    continue

                soup = BeautifulSoup(resp.text, "html.parser")

                # Strategy 1: Target all anchor links that point to individual news releases
                candidate_links = []
                for a in soup.find_all("a", href=True):
                    href = a["href"].strip()
                    # Skip home, self link, pagination, and system anchors
                    if not href or href == target_url or href.startswith("#") or "javascript:" in href.lower():
                        continue
                    
                    # Target news article paths
                    if "/news/" in href and href.rstrip("/") != "https://megauranium.com/news":
                        candidate_links.append(a)
                    elif "/20" in href and any(k in href for k in ["mega", "uranium", "press", "release"]):
                        candidate_links.append(a)

                # Fallback: Agar specific patterns na milein to table rows / div rows scan karo
                if not candidate_links:
                    candidate_links = soup.select(".entry-title a, h2 a, h3 a, tr a")

                for a_tag in candidate_links:
                    raw_href = a_tag["href"].strip()
                    resolved_url = urljoin(self.BASE_URL, raw_href)

                    # PDF drop check
                    final_url = self.filter_pdf(resolved_url)
                    if not final_url:
                        continue

                    title = self.clean_text(a_tag.get_text())
                    
                    # Context container dhoondo date aur summary ke liye
                    parent = a_tag.find_parent("tr") or a_tag.find_parent("article") or a_tag.find_parent("div", class_=lambda c: c and any(k in c.lower() for k in ["post", "news", "row", "item"])) or a_tag.parent

                    if not title or len(title) < 10:
                        # Agar link me title nahi to parent heading se extract karo
                        heading = parent.find(["h1", "h2", "h3", "h4"]) if parent else None
                        title = self.clean_text(heading.get_text()) if heading else ""
                    
                    if not title or len(title) < 10:
                        continue

                    # Filter out navigation texts
                    if any(nav in title.lower() for nav in ["read more", "continue reading", "previous", "next", "privacy", "terms"]):
                        continue

                    # Date extraction
                    date_str = ""
                    if parent:
                        date_el = parent.find("time") or parent.find(class_=lambda c: c and any(k in str(c).lower() for k in ["date", "time", "published"]))
                        if date_el:
                            date_str = date_el.get_text(strip=True)
                        else:
                            text_block = parent.get_text(separator=" ", strip=True)
                            date_match = re.search(r"\b([A-Za-z]+\s+\d{1,2},?\s+\d{4}|\d{1,2}/\d{1,2}/\d{4}|\d{4}-\d{2}-\d{2})\b", text_block)
                            if date_match:
                                date_str = date_match.group(0)

                    # URL se year match fallback agar html me date na mile
                    if not date_str:
                        url_date = re.search(r"/(\d{4})/(\d{2})/", final_url)
                        if url_date:
                            date_str = f"{url_date.group(1)}-{url_date.group(2)}-01"

                    dt = self.parse_date(date_str)
                    pub_date_iso = dt.isoformat() if dt else datetime.now(timezone.utc).isoformat()

                    # Image extraction
                    img_tag = parent.find("img", src=True) if parent else None
                    img_url = urljoin(self.BASE_URL, img_tag["src"]) if img_tag else self.DEFAULT_IMAGE

                    # Summary
                    p_tag = parent.find("p") if parent else None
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

        # Fallback: Agar window ke andar items kam hon to list se populate karein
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

        # Standard 8 Schema fields enforce karna[cite: 12]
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
    scraper = MGAFFScraper(hours_limit=720, max_articles=15)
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