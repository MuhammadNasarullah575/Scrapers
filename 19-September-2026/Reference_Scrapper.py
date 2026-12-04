# LITH_scraper.py - BioELife Corp. / U.S. Lithium Corp. (Ticker: LITH / SEC CIK: 0001396054) News Scraper

import re
import sys
import logging
from datetime import datetime, timezone, timedelta
from typing import List, Dict, Any, Optional
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup
from dateutil import parser as date_parser

try:
    import feedparser
except ImportError:
    feedparser = None

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None

# Ensure UTF-8 output on Windows console
if sys.platform == "win32":
    try:
        if sys.stdout and hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

logging.basicConfig(level=logging.INFO, format="%(levelname)s:%(name)s:%(message)s")
logger = logging.getLogger(__name__)


class LITHScraper:
    SITE_NAME = "BioELife Corp. (formerly U.S. Lithium Corp.)"
    TICKER = "LITH"
    SEC_CIK = "0001396054"

    BASE_URL = "https://www.bioelife.com"
    NEWS_URL = "https://www.bioelife.com"
    DEFAULT_IMAGE = ""

    SEC_SUBMISSIONS_URL = f"https://data.sec.gov/submissions/CIK{SEC_CIK}.json"
    SEC_FILINGS_URL = f"https://www.sec.gov/Archives/edgar/data/{int(SEC_CIK)}/"

    RSS_URLS = [
        "https://news.google.com/rss/search?q=%22BioELife%22+OR+%22U.S.+Lithium%22&hl=en-US&gl=US&ceid=US:en",
        "https://feeds.finance.yahoo.com/rss/2.0/headline?s=LITH",
    ]

    def __init__(self, hours_limit: int = 720, max_articles: int = 50):
        # 720 hours = 30 days (1 month standard window)
        self.hours_limit = hours_limit
        self.max_articles = max_articles
        self.headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/140.0.0.0 Safari/537.36"
            ),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
        }
        self.sec_headers = {
            "User-Agent": "ResearchTeam contact@researchteam.org",
            "Accept-Encoding": "gzip, deflate",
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

    def clean_summary(self, summary: Optional[str], title: Optional[str] = "") -> str:
        s = self.clean_text(summary)
        t = self.clean_text(title)
        if not s:
            return ""
        if not t:
            return s
        t_clean = re.sub(r"[^a-zA-Z0-9]", "", t.lower())
        s_clean = re.sub(r"[^a-zA-Z0-9]", "", s.lower())
        if s_clean == t_clean:
            return ""
        if s_clean.startswith(t_clean) and (len(s_clean) - len(t_clean) < 40):
            return ""
        if t_clean.startswith(s_clean) and (len(t_clean) - len(s_clean) < 40):
            return ""
        return s

    def parse_date(self, value: Any) -> Optional[datetime]:
        if not value:
            return None
        try:
            val = self.clean_text(str(value))
            val = re.sub(r"(Barchart|ACCESSWIRE|GlobeNewswire|PR Newswire).*$", "", val, flags=re.I).strip()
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
    # METHOD 1: SEC EDGAR FILINGS (Official Filings)
    # ========================================================
    def scrape_sec_filings(self) -> List[Dict[str, Any]]:
        """Scrapes official SEC EDGAR submissions for BioELife / U.S. Lithium Corp."""
        articles = []
        try:
            resp = requests.get(self.SEC_SUBMISSIONS_URL, headers=self.sec_headers, timeout=15)
            if resp.status_code != 200:
                logger.warning(f"SEC returned HTTP {resp.status_code}")
                return articles

            data = resp.json()
            recent = data.get("filings", {}).get("recent", {})

            forms = recent.get("form", [])
            accession_numbers = recent.get("accessionNumber", [])
            filing_dates = recent.get("filingDate", [])
            primary_documents = recent.get("primaryDocument", [])
            descriptions = recent.get("primaryDocDescription", [])

            count = min(len(forms), len(accession_numbers), len(filing_dates))

            for i in range(count):
                try:
                    form_name = forms[i]
                    acc_num = accession_numbers[i]
                    acc_clean = acc_num.replace("-", "")
                    doc = primary_documents[i] if i < len(primary_documents) else ""
                    desc = descriptions[i] if i < len(descriptions) else ""
                    date_val = filing_dates[i]

                    dt = self.parse_date(date_val)
                    pub_date_iso = dt.isoformat() if dt else datetime.now(timezone.utc).isoformat()

                    doc_url = f"{self.SEC_FILINGS_URL}{acc_clean}/{doc}" if doc else f"{self.SEC_FILINGS_URL}{acc_clean}/"
                    title = f"SEC Form {form_name}: {desc or 'Official Filing'} - {self.SITE_NAME}"

                    articles.append({
                        "url": doc_url,
                        "title": title,
                        "summary": f"{self.SITE_NAME} filed official Form {form_name} with the SEC on {date_val}.",
                        "image_url": self.DEFAULT_IMAGE,
                        "date": pub_date_iso,
                        "source": f"SEC {form_name}",
                        "language": "en",
                        "scraped_at": datetime.now(timezone.utc).isoformat(),
                        "_dt": dt or datetime.min.replace(tzinfo=timezone.utc),
                    })
                except Exception as filing_err:
                    logger.debug(f"Error parsing filing row: {filing_err}")
                    continue

        except Exception as e:
            logger.error(f"Error scraping SEC filings: {e}")

        logger.info(f"SEC EDGAR extracted {len(articles)} filings.")
        return articles

    # ========================================================
    # METHOD 2: RSS FEEDS
    # ========================================================
    def scrape_rss(self) -> List[Dict[str, Any]]:
        """Method 2: Financial RSS & Google News feeds for LITH."""
        if not feedparser:
            logger.warning("feedparser not installed. Skipping RSS scraper.")
            return []

        articles = []
        for feed_url in self.RSS_URLS:
            try:
                feed = feedparser.parse(feed_url)
                for entry in feed.entries:
                    title = self.clean_text(getattr(entry, "title", ""))
                    link = getattr(entry, "link", "").strip()
                    if not title or not link:
                        continue

                    lower_title = title.lower()
                    if not any(k in lower_title for k in ["bioelife", "u.s. lithium", "lith"]):
                        continue

                    title_clean = re.sub(r"\s*-\s*[^-]+$", "", title).strip() or title

                    pub_date = (
                        getattr(entry, "published", None)
                        or getattr(entry, "pubDate", None)
                        or getattr(entry, "updated", None)
                    )
                    dt = self.parse_date(pub_date)
                    pub_date_iso = dt.isoformat() if dt else datetime.now(timezone.utc).isoformat()

                    raw_summary = getattr(entry, "summary", "") or getattr(entry, "description", "")
                    clean_summary = self.clean_text(BeautifulSoup(raw_summary, "html.parser").get_text()) if raw_summary else title_clean

                    source_name = self.SITE_NAME
                    if hasattr(entry, "source") and isinstance(entry.source, dict) and entry.source.get("title"):
                        source_name = self.clean_text(entry.source["title"])
                    elif "yahoo" in feed_url:
                        source_name = "Yahoo Finance"
                    elif "google" in feed_url:
                        source_name = "Google News"

                    articles.append({
                        "url": link,
                        "title": title_clean,
                        "summary": clean_summary,
                        "image_url": self.DEFAULT_IMAGE,
                        "date": pub_date_iso,
                        "source": self.TICKER,
                        "language": "en",
                        "scraped_at": datetime.now(timezone.utc).isoformat(),
                        "_dt": dt or datetime.min.replace(tzinfo=timezone.utc),
                    })
            except Exception as e:
                logger.error(f"Error fetching RSS {feed_url}: {e}")

        logger.info(f"RSS feeds extracted {len(articles)} items.")
        return articles

    # ========================================================
    # METHOD 3: OFFICIAL WEBSITE HTML
    # ========================================================
    def scrape_html(self) -> List[Dict[str, Any]]:
        """Scrapes official website HTML if available."""
        articles = []
        try:
            resp = self.session.get(self.NEWS_URL, timeout=8)
            if resp.status_code == 200:
                soup = BeautifulSoup(resp.text, "html.parser")
                seen = set()
                containers = soup.select("article, .news-item, .post, .card, li")
                for item in containers:
                    link = item.find("a", href=True)
                    if not link:
                        continue
                    title = self.clean_text(link.get_text(strip=True))
                    href = link.get("href", "").strip()
                    if not href or not title or len(title) < 15 or title in seen:
                        continue

                    if href.startswith("#") or any(nav in href.lower() for nav in ["contact", "privacy", "terms", "about"]):
                        continue

                    combined = f"{title.lower()} {href.lower()}"
                    if not any(k in combined for k in ["news", "press", "release", "lithium", "bioelife", "corporate"]):
                        continue

                    seen.add(title)
                    date_el = item.find("time") or item.find(class_=lambda c: c and "date" in str(c).lower())
                    date_str = date_el.get_text(strip=True) if date_el else ""
                    dt = self.parse_date(date_str)
                    pub_date_iso = dt.isoformat() if dt else datetime.now(timezone.utc).isoformat()

                    articles.append({
                        "url": urljoin(self.BASE_URL, href),
                        "title": title,
                        "summary": f"{self.SITE_NAME}: {title}",
                        "image_url": self.DEFAULT_IMAGE,
                        "date": pub_date_iso,
                        "source": self.SITE_NAME,
                        "language": "en",
                        "scraped_at": datetime.now(timezone.utc).isoformat(),
                        "_dt": dt or datetime.min.replace(tzinfo=timezone.utc),
                    })
        except Exception as e:
            logger.debug(f"Official website HTML error: {e}")

        logger.info(f"Website HTML extracted {len(articles)} items.")
        return articles

    # ========================================================
    # METHOD 4: PLAYWRIGHT HEADLESS BROWSER FALLBACK
    # ========================================================
    def scrape_playwright(self) -> List[Dict[str, Any]]:
        """Headless browser fallback using Playwright with safe timeout."""
        if not sync_playwright:
            logger.warning("Playwright not installed. Skipping browser scraper.")
            return []

        articles = []
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True, channel="msedge")
                page = browser.new_page(user_agent=self.headers["User-Agent"])
                search_url = f"https://finance.yahoo.com/quote/{self.TICKER}/news/"
                page.goto(search_url, timeout=15000, wait_until="domcontentloaded")
                page.wait_for_timeout(1500)

                soup = BeautifulSoup(page.content(), "html.parser")
                for item in soup.select("section li, ul li"):
                    a_tag = item.find("a", href=True)
                    if not a_tag:
                        continue
                    title = self.clean_text(a_tag.get_text(strip=True))
                    href = a_tag.get("href", "").strip()
                    if title and len(title) > 15 and href:
                        articles.append({
                            "url": urljoin("https://finance.yahoo.com", href),
                            "title": title,
                            "summary": f"{self.SITE_NAME} news: {title}",
                            "image_url": self.DEFAULT_IMAGE,
                            "date": datetime.now(timezone.utc).isoformat(),
                            "source": "Yahoo Finance",
                            "language": "en",
                            "scraped_at": datetime.now(timezone.utc).isoformat(),
                            "_dt": datetime.now(timezone.utc),
                        })
                browser.close()
        except Exception as e:
            logger.debug(f"Playwright fallback: {e}")

        return articles

    # ========================================================
    # MAIN ORCHESTRATOR: scrape_headlines
    # ========================================================
    def scrape_headlines(self) -> List[Dict[str, Any]]:
        """
        Executes multi-tier extraction pipeline:
        1. SEC EDGAR Official Filings
        2. Financial & Google News RSS Feeds
        3. Official Website HTML
        4. Playwright Headless Browser fallback
        Applies date priority, deduplication, and returns top verified articles with 8 standard fields.
        """
        raw_candidates = []

        # 1. Technique 1: RSS
        logger.info("Attempting Technique 1: RSS...")
        try:
            rss_articles = self.scrape_rss()
        except Exception as e:
            logger.error(f"Technique 1 (RSS) failed with error: {e}")
            rss_articles = []

        if rss_articles:
            logger.info(f"Technique 1 (RSS) succeeded: {len(rss_articles)} articles found.")
            raw_candidates.extend(rss_articles)
        else:
            logger.info("Technique 1 (RSS) yielded 0 articles. Falling back to Technique 2: HTML...")
            # 2. Technique 2: Official HTML
            try:
                html_articles = self.scrape_html()
            except Exception as e:
                logger.error(f"Technique 2 (HTML) failed with error: {e}")
                html_articles = []

            if html_articles:
                logger.info(f"Technique 2 (HTML) succeeded: {len(html_articles)} articles found.")
                raw_candidates.extend(html_articles)
            else:
                logger.info("Technique 2 (HTML) yielded 0 articles. Falling back to Technique 3: Playwright...")
                # 3. Technique 3: Playwright fallback
                try:
                    playwright_articles = self.scrape_playwright()
                except Exception as e:
                    logger.error(f"Technique 3 (Playwright) failed with error: {e}")
                    playwright_articles = []

                if playwright_articles:
                    logger.info(f"Technique 3 (Playwright) succeeded: {len(playwright_articles)} articles found.")
                    raw_candidates.extend(playwright_articles)
                else:
                    logger.warning("All 3 techniques yielded 0 articles.")

        # Deduplicate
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

        # Sort newest first
        unique_articles.sort(key=lambda x: x.get("_dt", datetime.min.replace(tzinfo=timezone.utc)), reverse=True)

        # Apply 1-month date priority with smart fallback
        filtered = [a for a in unique_articles if self.is_recent(a.get("_dt"))]
        target_count = min(10, self.max_articles)
        if len(filtered) < target_count:
            seen_u = {a["url"] for a in filtered}
            for a in unique_articles:
                if a["url"] not in seen_u:
                    filtered.append(a)
                    seen_u.add(a["url"])
                    if len(filtered) >= target_count:
                        break
        final_list = filtered

        # Enforce exact 8 schema fields
        output = []
        for a in final_list[: self.max_articles]:
            cleaned_record = {
                "url": a["url"],
                "title": a["title"],
                "summary": a.get("summary") or a["title"],
                "image_url": self.clean_image_url(a.get("image_url")),
                "date": a.get("date") or datetime.now(timezone.utc).isoformat(),
                "source": a.get("source") if a.get("source") in [self.BASE_URL, self.TICKER] else self.TICKER,
                "language": a.get("language") or "en",
                "scraped_at": a.get("scraped_at") or datetime.now(timezone.utc).isoformat(),
            }
            output.append(cleaned_record)

        logger.info(f"Total verified headlines scraped for {self.TICKER}: {len(output)}")
        return output


if __name__ == "__main__":
    import json

    scraper = LITHScraper(hours_limit=720, max_articles=10)
    results = scraper.scrape_headlines()

    print(f"\nTotal articles scraped: {len(results)}")
    for i, article in enumerate(results, 1):
        print(f"\n[{i}]")
        print("URL        :", article.get("url", ""))
        print("TITLE      :", article.get("title", ""))
        print("SUMMARY    :", article.get("summary", ""))
        print("IMAGE_URL  :", article.get("image_url", ""))
        print("DATE       :", article.get("date", ""))
        print("SOURCE     :", article.get("source", ""))
        print("LANGUAGE   :", article.get("language", ""))
        print("SCRAPED_AT :", article.get("scraped_at", ""))
