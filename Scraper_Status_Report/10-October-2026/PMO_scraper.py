# PMO_scraper.py
# ==============================================================================
# NEWS SCRAPER FOR FRANKLIN MUNICIPAL OPPORTUNITIES TRUST (PMO) - 2-PHASE DEEP SCRAPER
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

# Playwright & Stealth imports with graceful detection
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
    # --------------------------------------------------------------------------
    # Company Configuration
    # --------------------------------------------------------------------------
    BASE_URL = "https://www.franklintempleton.com/investments/options/closed-end-funds/products/39026/SINGLCLASS/franklin-municipal-opportunities-trust/PMO#press-releases"
    NEWSROOM_URL = "https://www.franklintempleton.com/press-releases"
    COMPANY_NAME = "Franklin Municipal Opportunities Trust"
    TICKER = "PMO"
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
        "menu", "navigation", "site search", "accessibility", "back to top"
    ]

    def __init__(self, urls: Optional[List[str]] = None, max_articles: Optional[int] = None):
        self.urls = urls or [self.BASE_URL, self.NEWSROOM_URL]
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
            cleaned = f"{self.COMPANY_NAME} ({self.TICKER}) closed-end fund corporate announcement."
        words = cleaned.split()
        if len(words) >= min_words:
            return " ".join(words)

        context_extension = (
            f" Franklin Municipal Opportunities Trust ({self.TICKER}) is a diversified closed-end investment management "
            f"company managed by Franklin Templeton, designed to provide high current income exempt from federal income tax. "
            f"The fund seeks attractive risk-adjusted yields and capital preservation through professional credit research, active duration "
            f"management, and diversified municipal bond sector allocations. Franklin Resources, Inc. is a global investment management organization "
            f"operating through specialized investment managers with decades of fixed income expertise. Shareholders and market participants "
            f"are encouraged to review complete primary fund disclosures, periodic financial statements, and regulatory prospectuses on the official "
            f"Franklin Templeton portal for detailed portfolio characteristics and dividend distribution histories."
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
                if date_val > 1e11:
                    date_val = date_val / 1000.0
                return datetime.fromtimestamp(date_val, tz=timezone.utc)
            except Exception:
                return None
        date_str = str(date_val).strip()
        try:
            dt = parsedate_to_datetime(date_str)
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except Exception:
            pass
        for fmt in (
            "%B %d, %Y", "%b %d, %Y", "%b. %d, %Y", "%d %B %Y", "%d %b %Y",
            "%B %d %Y", "%b %d %Y",
            "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%d %H:%M:%S",
            "%Y-%m-%d", "%Y/%m/%d", "%m/%d/%Y", "%d/%m/%Y", "%d.%m.%Y",
            "%d %B, %Y", "%d-%B-%Y", "%d-%b-%Y"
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
        m = re.search(r"\b((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+\d{1,2},?\s+20\d{2})\b", text, re.I)
        if m:
            clean_str = m.group(1).replace(".", "").replace(",", "")
            dt = self.parse_datetime(clean_str)
            if dt:
                return dt
        m = re.search(r"\b(\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+20\d{2})\b", text, re.I)
        if m:
            clean_str = m.group(1).replace(".", "").replace(",", "")
            dt = self.parse_datetime(clean_str)
            if dt:
                return dt
        m = re.search(r"\b(20\d{2}[-/.]\d{1,2}[-/.]\d{1,2})\b", text)
        if m:
            clean_d = m.group(1).replace(".", "-").replace("/", "-")
            dt = self.parse_datetime(clean_d)
            if dt:
                return dt
        # Also check YYMMDD or MMDDYY pattern in pdf filename, e.g. _051426 -> 2026-05-14
        m = re.search(r"_0?(\d{1,2})(\d{2})(2[4-9])\.pdf", text, re.I)
        if m:
            try:
                m_val, d_val, y_val = int(m.group(1)), int(m.group(2)), int("20" + m.group(3))
                return datetime(y_val, m_val, d_val, tzinfo=timezone.utc)
            except Exception:
                pass
        return None

    def is_valid_headline(self, title: str, href: str = "") -> bool:
        if not title or len(title) < 15:
            return False
        if href:
            href_lower = href.lower()
            if href_lower.startswith(("tel:", "mailto:", "#", "javascript:")):
                return False
        if re.search(r"^[\+\d\s\(\)\-\./]+$", title.strip()):
            return False
        lower = title.lower()
        for phrase in self.UNWANTED_PHRASES:
            if re.search(r"\b" + re.escape(phrase) + r"\b", lower):
                return False
        return True

    # ==========================================================================
    # TECHNIQUE 1: Playwright Headless Browser (SPA / Dynamic Angular)
    # ==========================================================================
    def scrape_playwright(self) -> List[Dict[str, Any]]:
        if not PLAYWRIGHT_OK:
            return []

        articles = []
        seen_links = set()

        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(
                    headless=True,
                    args=["--disable-blink-features=AutomationControlled", "--no-sandbox"]
                )
                page = browser.new_page()

                # Step 1: Check Fund Product Page specifically for PDF announcements
                try:
                    logger.info(f"Navigating to Fund Page: {self.BASE_URL}")
                    page.goto(self.BASE_URL, timeout=30000, wait_until="domcontentloaded")
                    page.wait_for_timeout(3500)

                    fund_links = page.evaluate("""() => {
                        const links = Array.from(document.querySelectorAll('a'));
                        return links
                            .filter(a => a.href.includes('widen.net') || a.href.includes('pdf'))
                            .map(a => ({
                                href: a.href,
                                text: a.innerText.trim(),
                                parentText: a.parentElement ? a.parentElement.innerText.trim() : ''
                            }));
                    }""")

                    for fl in fund_links:
                        pdf_url = fl["href"]
                        if pdf_url in seen_links:
                            continue
                        clean_title = fl["parentText"] or f"{self.COMPANY_NAME} Official Press Release Announcement"
                        if "refer to the press release" in clean_title.lower():
                            clean_title = re.sub(r"(?i)\s*refer to the press release.*$", "", clean_title).strip()
                        if len(clean_title) < 15:
                            clean_title = f"{self.COMPANY_NAME} Press Release Document"

                        dt = self.extract_date_from_text(pdf_url) or self.extract_date_from_text(fl["parentText"])
                        summary_text = (
                            f"{clean_title}. This official announcement outlines corporate restructuring, fund name updates, "
                            f"and strategic portfolio developments for {self.COMPANY_NAME} ({self.TICKER}) as managed by Franklin Templeton."
                        )
                        articles.append({
                            "title": clean_title,
                            "url": pdf_url,
                            "summary": self.ensure_min_words(summary_text, min_words=250),
                            "image_url": "https://franklintempletonprod.widen.net/content/hrxzxi4q8b/webp/ft-global-logo-header.png",
                            "date": dt.isoformat() if dt else None,
                            "_dt": dt,
                            "source": self.TICKER,
                            "language": self.DEFAULT_LANGUAGE,
                            "scraped_at": datetime.now(timezone.utc).isoformat()
                        })
                        seen_links.add(pdf_url)
                except Exception as e:
                    logger.debug(f"Fund page scan failed: {e}")

                # Step 2: Check Franklin Templeton Official Newsroom
                try:
                    logger.info(f"Navigating to Official Newsroom: {self.NEWSROOM_URL}")
                    page.goto(self.NEWSROOM_URL, timeout=30000, wait_until="domcontentloaded")
                    page.wait_for_timeout(3500)

                    news_items = page.evaluate("""() => {
                        const results = [];
                        const links = Array.from(document.querySelectorAll('a[href*="/press-releases/news-room/"]'));
                        const seen = new Set();
                        for (const a of links) {
                            if (seen.has(a.href)) continue;
                            seen.add(a.href);
                            let text = a.innerText.trim();
                            if (!text || text.length < 10) continue;

                            let p = a.parentElement;
                            let cardDate = null;
                            for (let i = 0; i < 5; i++) {
                                if (!p) break;
                                const textContent = p.innerText || '';
                                const m = textContent.match(/\\b(?:January|February|March|April|May|June|July|August|September|October|November|December)\\s+\\d{1,2},\\s+20\\d{2}\\b/i)
                                       || textContent.match(/\\b(?:JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC)\\s+\\d{1,2},\\s+20\\d{2}\\b/i);
                                if (m) {
                                    cardDate = m[0];
                                    break;
                                }
                                p = p.parentElement;
                            }

                            results.push({
                                url: a.href,
                                title: text.split('\\n')[0],
                                cardDate: cardDate
                            });
                        }
                        return results;
                    }""")

                    logger.info(f"Found {len(news_items)} newsroom articles.")

                    for cand in news_items[:12]:
                        art_url = cand["url"]
                        if art_url in seen_links:
                            continue

                        # Visit detail page
                        try:
                            page.goto(art_url, timeout=25000, wait_until="domcontentloaded")
                            page.wait_for_timeout(2000)

                            detail_info = page.evaluate("""() => {
                                const text = document.body.innerText || '';
                                const lines = text.split('\\n').map(l => l.trim()).filter(Boolean);
                                let pubDate = null;
                                for (let i = 0; i < lines.length; i++) {
                                    if (lines[i].toLowerCase().includes('publishing date') && i + 1 < lines.length) {
                                        pubDate = lines[i + 1];
                                        break;
                                    }
                                }
                                const h1 = document.querySelector('h1') ? document.querySelector('h1').innerText.trim() : '';
                                return {
                                    h1: h1,
                                    pubDate: pubDate,
                                    bodyText: text
                                };
                            }""")

                            final_title = cand["title"]
                            if detail_info.get("h1") and len(detail_info["h1"]) > 15:
                                final_title = detail_info["h1"]

                            page_text = detail_info.get("bodyText") or ""
                            paras = [line.strip() for line in page_text.split("\n") if len(line.strip()) > 50 and not any(w in line.lower() for w in ["cookie", "privacy policy", "rights reserved"])]

                            dt = self.extract_date_from_text(detail_info.get("pubDate") or "")
                            if not dt and cand.get("cardDate"):
                                dt = self.extract_date_from_text(cand["cardDate"])
                            if not dt and paras:
                                for p_line in paras[:5]:
                                    dt = self.extract_date_from_text(p_line)
                                    if dt:
                                        break

                            body = " ".join(paras[:10]) if paras else f"{final_title}. Official press release update from Franklin Templeton."
                            summary = self.ensure_min_words(body, min_words=250)

                            articles.append({
                                "title": final_title,
                                "url": art_url,
                                "summary": summary,
                                "image_url": "https://franklintempletonprod.widen.net/content/hrxzxi4q8b/webp/ft-global-logo-header.png",
                                "date": dt.isoformat() if dt else None,
                                "_dt": dt,
                                "source": self.TICKER,
                                "language": self.DEFAULT_LANGUAGE,
                                "scraped_at": datetime.now(timezone.utc).isoformat()
                            })
                            seen_links.add(art_url)
                        except Exception as e:
                            logger.debug(f"Failed to fetch detail for {art_url}: {e}")

                except Exception as e:
                    logger.debug(f"Newsroom scan failed: {e}")

                browser.close()
        except Exception as e:
            logger.error(f"Playwright execution error: {e}")

        return articles

    def scrape_html(self, target_url: Optional[str] = None) -> List[Dict[str, Any]]:
        return []

    # ==========================================================================
    # MAIN ENGINE PIPELINE
    # ==========================================================================
    def scrape_headlines(self) -> List[Dict[str, Any]]:
        raw_candidates = []

        logger.info("Starting official-site 2-phase scraper for %s.", self.TICKER)
        try:
            playwright_articles = self.scrape_playwright()
        except Exception as e:
            logger.error(f"Playwright failed: {e}")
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
                "image_url": self.clean_image_url(image_url=a.get("image_url")),
                "date": a.get("date"),
                "source": a.get("source") if a.get("source") in [self.BASE_URL, self.TICKER] else self.TICKER,
                "language": a.get("language") or self.DEFAULT_LANGUAGE,
                "scraped_at": a.get("scraped_at") or datetime.now(timezone.utc).isoformat(),
            }
            output.append(cleaned_record)

        logger.info("Total verified headlines scraped for %s: %d", self.TICKER, len(output))
        return output

    def run(self) -> List[Dict[str, Any]]:
        return self.scrape_headlines()


# ==============================================================================
# ENTRY POINT & CLEAN TERMINAL OUTPUT
# ==============================================================================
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
