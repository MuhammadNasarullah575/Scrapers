# MHH.py - Mastech Digital, Inc. (Ticker: MHH) News & Events Scraper

import re
import sys
import logging
from datetime import datetime, timezone, timedelta
from typing import List, Dict, Any, Optional
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup
from dateutil import parser as date_parser

# Windows console encoding fix
if sys.platform == "win32":
    try:
        if sys.stdout and hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
logger = logging.getLogger(__name__)


class MHHScraper:
    SITE_NAME = "Mastech Digital, Inc."
    TICKER = "MHH"
    BASE_URL = "https://investors.mastechdigital.com"

    # Multi-links to scrape
    TARGET_URLS = [
        "https://investors.mastechdigital.com/news-events/news-releases",
        "https://investors.mastechdigital.com/news-events/events",
    ]

    DEFAULT_IMAGE = ""

    def __init__(self, hours_limit: int = 720, max_articles: int = 30):
        # 720 hours = 30 days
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
        """PDF URL milne par usay null kar deta hai taaki time waste na ho."""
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
    # METHOD: DIRECT HTML PAGE SCRAPER (FIRST PRIORITY)
    # ========================================================
    def scrape_html_pages(self) -> List[Dict[str, Any]]:
        """Directly parses HTML from all target URLs without using RSS."""
        articles = []

        for target_url in self.TARGET_URLS:
            logger.info(f"Direct scraping page: {target_url}")
            try:
                resp = self.session.get(target_url, timeout=15)
                if resp.status_code != 200:
                    logger.warning(f"Failed to fetch {target_url} (HTTP {resp.status_code})")
                    continue

                soup = BeautifulSoup(resp.text, "html.parser")

                # Parse News Releases
                if "news-releases" in target_url:
                    rows = soup.select(
                        "table.nirtable tbody tr, .views-row, "
                        "article, .news-releases-row, div.field--name-node-title"
                    )

                    for row in rows:
                        link_tag = row.find("a", href=True)
                        if not link_tag:
                            continue

                        title = self.clean_text(link_tag.get_text())
                        if not title or len(title) < 10:
                            continue

                        raw_href = link_tag.get("href", "").strip()
                        resolved_url = urljoin(self.BASE_URL, raw_href)

                        # Drop PDF
                        final_url = self.filter_pdf(resolved_url)
                        if not final_url:
                            continue

                        date_tag = (
                            row.find("time")
                            or row.find(class_=lambda c: c and "date" in str(c).lower())
                            or row.find("td", class_=lambda c: c and "date" in str(c).lower())
                        )
                        date_str = date_tag.get_text(strip=True) if date_tag else ""

                        # Fallback date pattern match if tag not identified
                        if not date_str:
                            match = re.search(r"\b\d{1,2}/\d{1,2}/\d{2,4}\b", row.get_text(separator=" "))
                            if match:
                                date_str = match.group(0)

                        dt = self.parse_date(date_str)
                        pub_date_iso = dt.isoformat() if dt else datetime.now(timezone.utc).isoformat()

                        articles.append({
                            "url": final_url,
                            "title": title,
                            "summary": f"{self.SITE_NAME}: {title}",
                            "image_url": self.DEFAULT_IMAGE,
                            "date": pub_date_iso,
                            "source": self.TICKER,
                            "language": "en",
                            "scraped_at": datetime.now(timezone.utc).isoformat(),
                            "_dt": dt or datetime.min.replace(tzinfo=timezone.utc),
                        })

                # Parse Events
                elif "events" in target_url:
                    event_containers = soup.select(
                        ".views-row, article, .event-item, "
                        "table.nirtable tbody tr, .event-container"
                    )

                    for ev in event_containers:
                        link_tag = ev.find("a", href=True)
                        title_el = (
                            ev.find(class_=lambda c: c and "title" in str(c).lower())
                            or ev.find(["h2", "h3", "h4"])
                            or link_tag
                        )
                        if not title_el:
                            continue

                        title = self.clean_text(title_el.get_text())
                        if not title or len(title) < 6:
                            continue

                        raw_href = link_tag.get("href", "").strip() if link_tag else ""
                        resolved_url = urljoin(self.BASE_URL, raw_href) if raw_href else target_url

                        # Drop PDF
                        final_url = self.filter_pdf(resolved_url)
                        if not final_url:
                            continue

                        date_tag = (
                            ev.find("time")
                            or ev.find(class_=lambda c: c and ("date" in str(c).lower() or "time" in str(c).lower()))
                        )
                        date_str = date_tag.get_text(strip=True) if date_tag else ""

                        dt = self.parse_date(date_str)
                        pub_date_iso = dt.isoformat() if dt else datetime.now(timezone.utc).isoformat()

                        articles.append({
                            "url": final_url,
                            "title": f"Event: {title}",
                            "summary": f"{self.SITE_NAME} Event: {title}",
                            "image_url": self.DEFAULT_IMAGE,
                            "date": pub_date_iso,
                            "source": self.TICKER,
                            "language": "en",
                            "scraped_at": datetime.now(timezone.utc).isoformat(),
                            "_dt": dt or datetime.min.replace(tzinfo=timezone.utc),
                        })

            except Exception as e:
                logger.error(f"Error scraping {target_url}: {e}")

        logger.info(f"Page parser extracted {len(articles)} total records.")
        return articles

    # ========================================================
    # MAIN SCRAPING PIPELINE: scrape_headlines
    # ========================================================
    def scrape_headlines(self) -> List[Dict[str, Any]]:
        """Main orchestrator: extracts records, deduplicates, prioritizes dates."""
        raw_candidates = self.scrape_html_pages()

        # Deduplication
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

        # Sort newest first
        unique_articles.sort(key=lambda x: x.get("_dt", datetime.min.replace(tzinfo=timezone.utc)), reverse=True)

        # Apply recency window filter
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

        # Standard 8 schema fields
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
    scraper = MHHScraper(hours_limit=720, max_articles=15)
    results = scraper.scrape_headlines()

    print("\n" + "=" * 80)
    print(f"TERMINAL SCRAPING RESULTS: {scraper.SITE_NAME} ({scraper.TICKER})")
    print(f"Total Unique Records Found: {len(results)}")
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