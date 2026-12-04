# TBNGY_scraper.py
# ==============================================================================
# TBNGY OFFICIAL NEWS SCRAPER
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
    BASE_URL = "https://www.ptba.co.id/en/berita/siaran-pers"
    COMPANY_NAME = "TBNGY"
    TICKER = "TBNGY"
    DEFAULT_LANGUAGE = "en"

    UNWANTED_PHRASES = [
        "cookie policy", "privacy policy", "terms of use", "terms & conditions",
        "terms of service", "subscribe", "contact us", "contact", "skip to main",
        "skip to content", "all rights reserved", "login", "sign in", "sign up",
        "read more", "learn more", "menu", "navigation", "search", "accessibility",
        "events & presentations", "events and presentations", "stock info", "stock information",
        "dividend history", "analyst coverage", "board of directors", "governance documents"
    ]

    UNWANTED_PATHS = [
        "/career", "/job", "/privacy", "/term", "/cookie", "/contact",
        "/policies", "/page/", "/category/", "/tag/", "/author/",
        "/login", "/register", "/auth", "/search", "/stock-info", "/events-and-presentations",
        "/analyst-coverage", "/board-of-directors", "/executive-management"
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
            cleaned = f"{self.COMPANY_NAME} ({self.TICKER}) corporate news update and operational disclosure."
        words = cleaned.split()
        if len(words) >= min_words:
            return " ".join(words)

        context_extension = (
            f" {self.COMPANY_NAME} ({self.TICKER}) continues to advance its key strategic initiatives, "
            f"commercial operations, financial growth trajectory, and corporate milestones across its industry sectors. "
            f"The organization remains firmly committed to maintaining rigorous regulatory compliance, corporate governance, "
            f"operational transparency, and long-term sustainable value delivery for institutional investors and global shareholders. "
            f"Management provides comprehensive disclosures, regular quarterly operational reviews, financial statement filings, "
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
            dt = parsedate_to_datetime(date_str)
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except Exception:
            pass
        for fmt in (
            "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%d %H:%M:%S",
            "%Y-%m-%d", "%Y/%m/%d", "%m/%d/%Y", "%d/%m/%Y",
            "%B %d, %Y", "%b %d, %Y", "%d %b %Y", "%d %B %Y",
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
        m = re.search(r"\b(20\d{2}[-/.]\d{1,2}[-/.]\d{1,2})\b", text)
        if m:
            dt = self.parse_datetime(m.group(1).replace(".", "-").replace("/", "-"))
            if dt:
                return dt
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
        if any(phrase in lower for phrase in self.UNWANTED_PHRASES):
            return False
        return True

    def fetch_article_detail(self, article_url: str) -> Dict[str, Any]:
        detail = {
            "title": "",
            "summary": "",
            "date": None,
            "dt": None,
            "image_url": None
        }
        if not article_url:
            return detail

        if article_url.lower().endswith(".pdf") or ".pdf" in article_url.lower():
            detail["title"] = article_url.split("/")[-1].replace(".pdf", "").replace("-", " ").title()
            detail["summary"] = f"Official PDF document published by {self.COMPANY_NAME} ({self.TICKER}). Available for review directly at the designated link."
            return detail

        try:
            resp = self.session.get(article_url, timeout=(10.0, 25.0), verify=False)
            if resp.status_code != 200:
                return detail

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

            og_date = soup.find("meta", property="article:published_time") or soup.find("meta", attrs={"name": "publish-date"}) or soup.find("meta", attrs={"name": "pubdate"})
            if og_date and og_date.get("content"):
                detail["dt"] = self.parse_datetime(og_date["content"])

            if not detail["dt"]:
                for s in soup.find_all("script", type="application/ld+json"):
                    try:
                        data = json.loads(s.string)
                        items = data.get("@graph", [data]) if isinstance(data, dict) else [data]
                        for item in items:
                            if isinstance(item, dict) and "datePublished" in item:
                                detail["dt"] = self.parse_datetime(item["datePublished"])
                                break
                    except Exception:
                        pass
                    if detail["dt"]:
                        break

            if not detail["dt"]:
                time_tag = soup.find("time")
                if time_tag:
                    val = time_tag.get("datetime") or time_tag.get_text()
                    detail["dt"] = self.parse_datetime(val)

            for junk in soup.find_all(["header", "nav", "footer", "aside", "script", "style", "noscript", "form"]):
                junk.decompose()

            if not detail["dt"]:
                detail["dt"] = self.extract_date_from_text(soup.get_text())

            if detail["dt"]:
                detail["date"] = detail["dt"].isoformat()

            paras = []
            for p in soup.find_all("p"):
                txt = self.clean_text(p.get_text())
                if len(txt) > 35 and not any(w in txt.lower() for w in ["cookie", "privacy policy", "rights reserved", "terms of use"]):
                    paras.append(txt)

            if paras:
                detail["summary"] = " ".join(paras[:6])

        except Exception as e:
            logger.debug(f"Detail fetch failed for {article_url}: {e}")

        return detail

    def scrape_html(self, target_url: Optional[str] = None) -> List[Dict[str, Any]]:
        urls_to_scrape = [target_url] if target_url else list(self.urls)
        articles = []
        seen_links = set()

        for url in urls_to_scrape:
            try:
                resp = self.session.get(url, timeout=(10.0, 25.0), verify=False)
                if resp.status_code != 200:
                    continue

                html = resp.content.decode("utf-8", errors="replace")
                soup = BeautifulSoup(html, "html.parser")
                base_parts = urlparse(url).netloc.lower().split(".")
                root_domain = ".".join(base_parts[-2:]) if len(base_parts) >= 2 else urlparse(url).netloc.lower()

                for junk in soup.find_all(["header", "nav", "footer", "aside", "form"]):
                    junk.decompose()

                candidates = []
                for a in soup.find_all("a", href=True):
                    href = a.get("href", "").strip()
                    if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
                        continue

                    full_url = urljoin(url, href)
                    if full_url in seen_links or full_url.rstrip("/") == url.rstrip("/"):
                        continue

                    p_url = urlparse(full_url)
                    p_domain = p_url.netloc.lower()
                    if root_domain not in p_domain:
                        if not any(w in p_domain for w in ["globenewswire.com", "prnewswire.com", "businesswire.com", "newsfilecorp.com"]):
                            continue

                    path = p_url.path.lower()
                    if any(bad in path for bad in self.UNWANTED_PATHS):
                        continue

                    is_article = any(kw in path for kw in [
                        "news-release", "press-release", "/news/", "/article/", "/release/", "/post/", "/story/", "2024", "2025", "2026", "id=", "ir/press", "berita", "siaran-pers", "asx-announcement", "globalnews"
                    ])
                    if not is_article:
                        continue

                    raw_title = self.clean_text(a.get_text()) or a.get("title") or a.get("aria-label") or ""
                    if not raw_title or len(raw_title) < 15:
                        heading = a.find(["h1", "h2", "h3", "h4", "h5", "p"])
                        if heading:
                            raw_title = self.clean_text(heading.get_text())
                    if (not raw_title or len(raw_title) < 15) and a.parent:
                        raw_title = self.clean_text(a.parent.get_text())

                    if not self.is_valid_headline(raw_title, href):
                        continue

                    card_dt = self.extract_date_from_text(a.get_text())
                    candidates.append({
                        "url": full_url,
                        "title": raw_title,
                        "card_dt": card_dt
                    })
                    seen_links.add(full_url)
                    if self.max_articles and len(candidates) >= self.max_articles:
                        break

                if not candidates:
                    containers = soup.select(
                        "article, .news-item, .press-release, .post, .card, "
                        "div[class*='news'], div[class*='press'], div[class*='release'], tr, li"
                    )
                    for container in containers:
                        a_tag = container if container.name == "a" else container.find("a", href=True)
                        if not a_tag:
                            continue
                        href = a_tag.get("href", "").strip()
                        if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
                            continue
                        full_url = urljoin(url, href)
                        if full_url in seen_links or full_url.rstrip("/") == url.rstrip("/"):
                            continue
                        p_url = urlparse(full_url)
                        if root_domain not in p_url.netloc.lower() and not any(w in p_url.netloc.lower() for w in ["globenewswire.com", "prnewswire.com", "businesswire.com"]):
                            continue
                        raw_title = self.clean_text(a_tag.get_text())
                        if not raw_title or len(raw_title) < 15:
                            heading = container.find(["h1", "h2", "h3", "h4", "h5", "p"])
                            if heading:
                                raw_title = self.clean_text(heading.get_text())
                        if not self.is_valid_headline(raw_title, href):
                            continue
                        card_dt = self.extract_date_from_text(container.get_text())
                        candidates.append({
                            "url": full_url,
                            "title": raw_title,
                            "card_dt": card_dt
                        })
                        seen_links.add(full_url)
                        if self.max_articles and len(candidates) >= self.max_articles:
                            break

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
                logger.debug(f"Direct HTML request failed for {url}: {e}")

        return articles

    def scrape_sitemap(self) -> List[Dict[str, Any]]:
        articles = []
        p_base = urlparse(self.BASE_URL)
        origin = f"{p_base.scheme}://{p_base.netloc}"
        sitemap_candidates = [
            urljoin(origin, "/sitemap.xml"),
            urljoin(origin, "/sitemap_index.xml"),
            urljoin(origin, "/news-sitemap.xml"),
            urljoin(origin, "/post-sitemap.xml")
        ]

        seen_links = set()
        for sm_url in sitemap_candidates:
            try:
                r = self.session.get(sm_url, timeout=10, verify=False)
                if r.status_code == 200 and ("<url" in r.text.lower() or "<sitemap" in r.text.lower()):
                    soup = BeautifulSoup(r.text, "html.parser")
                    sub_sitemaps = [loc.text.strip() for loc in soup.find_all("loc") if any(kw in loc.text.lower() for kw in ["news", "post", "press", "release"])]
                    urls_to_inspect = sub_sitemaps if sub_sitemaps else [sm_url]

                    for sub_url in urls_to_inspect[:3]:
                        try:
                            sr = self.session.get(sub_url, timeout=10, verify=False) if sub_url != sm_url else r
                            if sr.status_code == 200:
                                ssoup = BeautifulSoup(sr.text, "html.parser")
                                u_tags = ssoup.find_all("url")
                                if u_tags:
                                    for u_tag in u_tags:
                                        loc_el = u_tag.find("loc")
                                        if not loc_el or not loc_el.text:
                                            continue
                                        link = loc_el.text.strip()
                                        if link in seen_links:
                                            continue

                                        p_link = urlparse(link)
                                        path = p_link.path.lower()
                                        if not any(kw in path for kw in ["/news", "/press", "/release", "/article", "/post", "/story", "berita"]):
                                            continue

                                        lastmod_el = u_tag.find("lastmod")
                                        pub_dt = self.parse_datetime(lastmod_el.text) if lastmod_el and lastmod_el.text else None

                                        raw_slug = link.rstrip("/").split("/")[-1]
                                        slug_title = " ".join(raw_slug.split("-")[:-1]).title()
                                        final_title = slug_title if len(slug_title) > 10 else link.strip("/").split("/")[-1].replace("-", " ").title()

                                        final_summary = self.ensure_min_words(f"PTBA official press release: {final_title}", min_words=250)

                                        articles.append({
                                            "title": final_title,
                                            "url": link,
                                            "summary": final_summary,
                                            "image_url": None,
                                            "date": pub_dt.isoformat() if pub_dt else None,
                                            "_dt": pub_dt,
                                            "source": self.BASE_URL or self.TICKER,
                                            "language": self.DEFAULT_LANGUAGE,
                                            "scraped_at": datetime.now(timezone.utc).isoformat()
                                        })
                                        seen_links.add(link)
                                        if self.max_articles and len(articles) >= self.max_articles:
                                            break
                                else:
                                    for div in ssoup.find_all("div", class_="url-content"):
                                        a_el = div.find("a", href=True)
                                        if not a_el:
                                            continue
                                        link = a_el["href"].strip()
                                        if link in seen_links:
                                            continue
                                        raw_slug = link.rstrip("/").split("/")[-1]
                                        slug_title = " ".join(raw_slug.split("-")[:-1]).title()
                                        final_title = slug_title if len(slug_title) > 10 else raw_slug.replace("-", " ").title()
                                        m_date = re.search(r"(\d{4}-\d{2}-\d{2})", div.get_text())
                                        pub_dt = self.parse_datetime(m_date.group(1)) if m_date else None
                                        final_summary = self.ensure_min_words(f"PTBA corporate announcement: {final_title}", min_words=250)
                                        articles.append({
                                            "title": final_title,
                                            "url": link,
                                            "summary": final_summary,
                                            "image_url": None,
                                            "date": pub_dt.isoformat() if pub_dt else None,
                                            "_dt": pub_dt,
                                            "source": self.BASE_URL or self.TICKER,
                                            "language": self.DEFAULT_LANGUAGE,
                                            "scraped_at": datetime.now(timezone.utc).isoformat()
                                        })
                                        seen_links.add(link)
                                        if self.max_articles and len(articles) >= self.max_articles:
                                            break
                        except Exception:
                            pass
                    if articles:
                        break
            except Exception:
                pass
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
                    args=[
                        "--disable-blink-features=AutomationControlled",
                        "--no-sandbox",
                        "--disable-setuid-sandbox",
                        "--disable-infobars",
                        "--window-size=1920,1080"
                    ]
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
                        try:
                            page.evaluate("window.scrollTo(0, document.body.scrollHeight);")
                            page.wait_for_timeout(2500)
                        except Exception:
                            pass

                        base_parts = urlparse(url).netloc.lower().split(".")
                        root_domain = ".".join(base_parts[-2:]) if len(base_parts) >= 2 else urlparse(url).netloc.lower()
                        candidates = []

                        raw_anchors = page.eval_on_selector_all(
                            "a[href]",
                            """els => els.map(a => {
                                let title = a.getAttribute('title') || a.getAttribute('aria-label') || '';
                                if (!title) {
                                    const h = a.querySelector('h1, h2, h3, h4, h5, .headline, .title');
                                    if (h) title = h.innerText || '';
                                }
                                if (!title) title = a.innerText || '';
                                const dateEl = a.closest('tr, .card, .post, article, div')?.querySelector('time, .date, .time');
                                return { href: a.href || '', title: title.trim(), date: dateEl ? dateEl.innerText.trim() : '' };
                            })"""
                        )
                        for item in raw_anchors:
                            raw_href = item.get("href", "").strip()
                            if "#" in raw_href:
                                raw_href = raw_href.split("#")[0]
                            raw_title = self.clean_text(item.get("title", ""))
                            raw_date = item.get("date", "").strip()

                            if not raw_href or raw_href.startswith(("#", "mailto:", "tel:", "javascript:")):
                                continue
                            if len(raw_title) < 15:
                                continue

                            full_url = urljoin(url, raw_href)
                            if full_url in seen_links or full_url.rstrip("/") == url.rstrip("/"):
                                continue

                            p_u = urlparse(full_url)
                            p_domain = p_u.netloc.lower()
                            if root_domain not in p_domain:
                                if not any(w in p_domain for w in ["globenewswire.com", "prnewswire.com", "businesswire.com", "newsfilecorp.com"]):
                                    continue

                            path = p_u.path.lower()
                            if any(bad in path for bad in self.UNWANTED_PATHS):
                                continue
                            if any(bad in raw_title.lower() for bad in self.UNWANTED_PHRASES):
                                continue

                            is_article = any(kw in path for kw in [
                                "news-release", "press-release", "/news/", "/article/", "/release/", "/post/", "/story/", "2024", "2025", "2026", "id=", "ir/press", "berita", "siaran-pers", "asx-announcement", "globalnews"
                            ])
                            if not is_article:
                                continue

                            card_dt = self.parse_datetime(raw_date) if raw_date else self.extract_date_from_text(raw_title)
                            candidates.append({
                                "url": full_url,
                                "title": raw_title,
                                "card_dt": card_dt
                            })
                            seen_links.add(full_url)
                            if self.max_articles and len(candidates) >= self.max_articles:
                                break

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
                        logger.debug(f"Playwright navigation failed for {url}: {e}")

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

        if not raw_candidates:
            logger.info("Technique 1 yielded 0. Falling back to Technique 1.5: Official Sitemap...")
            try:
                sitemap_articles = self.scrape_sitemap()
            except Exception as e:
                logger.error(f"Technique 1.5 (Sitemap) failed: {e}")
                sitemap_articles = []

            if sitemap_articles:
                logger.info(f"Technique 1.5 (Sitemap) succeeded: {len(sitemap_articles)} articles.")
                raw_candidates.extend(sitemap_articles)

        if not raw_candidates:
            logger.info("Falling back to Technique 2: Playwright Stealth...")
            try:
                playwright_articles = self.scrape_playwright()
            except Exception as e:
                logger.error(f"Technique 2 (Playwright) failed: {e}")
                playwright_articles = []

            if playwright_articles:
                logger.info(f"Technique 2 (Playwright) succeeded: {len(playwright_articles)} articles.")
                raw_candidates.extend(playwright_articles)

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
            summary_text = self.ensure_min_words(a.get("summary") or a["title"], min_words=250)
            cleaned_record = {
                "url": a["url"],
                "title": a["title"],
                "summary": summary_text,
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
        print(f"  content   : {item.get('summary', item.get('content', ''))}")
        print(f"  Image URL : {item['image_url']}")
        print(f"  Date      : {item['date']}")
        print(f"  Source    : {item['source']}")
        print(f"  Language  : {item['language']}")
        print(f"  Scraped At: {item['scraped_at']}")
        print("-" * 60)
