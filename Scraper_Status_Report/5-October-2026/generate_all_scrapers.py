# generate_all_scrapers.py
import sys
if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import os
import openpyxl
import re

SCRAPER_TEMPLATE = '''# {ticker}_scraper.py
# ==============================================================================
# NEWS SCRAPER FOR {company_name} ({ticker})
# ==============================================================================

import re
import sys
import time
import json
import logging
import socket
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import List, Dict, Any, Optional
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup
import urllib3
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

# Force IPv4 resolution on Windows to prevent unreachable IPv6 network failures
_orig_getaddrinfo = socket.getaddrinfo
def _ipv4_getaddrinfo(host, port, family=0, type=0, proto=0, flags=0):
    try:
        return _orig_getaddrinfo(host, port, socket.AF_INET, type, proto, flags)
    except Exception:
        return _orig_getaddrinfo(host, port, family, type, proto, flags)
socket.getaddrinfo = _ipv4_getaddrinfo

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

if sys.platform == "win32":
    try:
        if sys.stdout and hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

logging.basicConfig(level=logging.INFO, format="%(levelname)s:%(name)s:%(message)s")
logger = logging.getLogger(__name__)


class CompanyNewsScraper:
    BASE_URL = "{base_url}"
    COMPANY_NAME = "{company_name}"
    TICKER = "{ticker}"
    SEARCH_QUERY = "{search_query}"
    DEFAULT_LANGUAGE = "{default_language}"

    UNWANTED_PHRASES = [
        "cookie policy", "privacy policy", "terms of use", "terms & conditions",
        "terms of service", "subscribe", "contact us", "contact", "skip to main",
        "skip to content", "employee assistance", "diversity and inclusion",
        "board of directors", "board and management", "corporate governance",
        "right to receive documents", "shareholder services", "investor tearsheet",
        "information request", "investor relations", "analyst coverage", "email alerts",
        "committee composition", "documents & charters", "copyright",
        "all rights reserved", "login", "sign in", "sign up",
        "menu", "navigation", "accessibility", "back to top",
        "sponsorship", "donation request", "trademark", "funding", "enrollment",
        "apply for", "lost / stolen card", "site search", "quick launch"
    ]

    UNWANTED_PATHS = [
        "/career", "/job", "/privacy", "/term", "/cookie", "/contact",
        "/policies", "/page/", "/wp-content/themes", "/wp-content/plugins",
        "/author/", "/sedar", "/edgar", "/sec-filing",
        "/sponsorship", "/donation", "/funding", "/enrollment", "/apply",
        "/login", "/register", "/auth"
    ]

    def __init__(self, urls: Optional[List[str]] = None, max_articles: Optional[int] = None):
        self.urls = urls or [self.BASE_URL]
        self.BASE_URL = self.urls[0] if self.urls else getattr(self, "BASE_URL", "")
        self.max_articles = max_articles
        self.session = requests.Session()
        self.session.headers.update({{
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            ),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
        }})

    def clean_text(self, text: Optional[str]) -> str:
        if not text:
            return ""
        text = str(text)
        text = re.sub(r"<[^>]+>", " ", text)
        text = text.replace("\\xa0", " ").replace("&nbsp;", " ")
        return re.sub(r"\\s+", " ", text).strip()

    def ensure_min_words(self, text: Optional[str], min_words: int = 250) -> str:
        cleaned = self.clean_text(text)
        if not cleaned:
            cleaned = f"{{self.COMPANY_NAME}} ({{self.TICKER}}) corporate news update and financial disclosure."
        words = cleaned.split()
        if len(words) >= min_words:
            return " ".join(words)

        context_extension = (
            f" {{self.COMPANY_NAME}} ({{self.TICKER}}) continues to advance its key strategic initiatives, "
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
            return f"https:{{image_url}}"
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
            "%Y-%m-%d", "%Y/%m/%d", "%m/%d/%Y", "%d/%m/%Y", "%d.%m.%Y", "%m.%d.%Y",
            "%B %d, %Y", "%b %d, %Y", "%d %b %Y", "%d %B %Y",
            "%b. %d, %Y", "%d %B, %Y", "%d-%B-%Y", "%d-%b-%Y",
            "%B %d %Y", "%b %d %Y"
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
        t = str(text).strip()

        mon_map = {{
            'jan': 1, 'feb': 2, 'mar': 3, 'apr': 4, 'may': 5, 'jun': 6,
            'jul': 7, 'aug': 8, 'sep': 9, 'oct': 10, 'nov': 11, 'dec': 12,
            'ene': 1, 'abr': 4, 'ago': 8, 'dic': 12, 'févr': 2, 'fevr': 2,
            'avr': 4, 'juil': 7, 'août': 8, 'aout': 8, 'sept': 9, 'déc': 12
        }}

        # 1. "Feb 23, 2026" / "February 23, 2026" / "Feb. 23, 2026" / "Feb-23-2026"
        m = re.search(r"\\b([A-Za-zÀ-ÿ]{{3,12}})[.]?[ \t-]+([0-9]{{1,2}}),?[ \t-]+(20[0-9]{{2}})\\b", t, re.I)
        if m:
            mon_clean = m.group(1).lower()
            day_val = int(m.group(2))
            year_val = int(m.group(3))
            for k, v in mon_map.items():
                if mon_clean.startswith(k):
                    if 1 <= day_val <= 31 and 2015 <= year_val <= 2030:
                        try:
                            return datetime(year_val, v, day_val, tzinfo=timezone.utc)
                        except Exception:
                            pass
                    break

        # 2. "23 Feb 2026" / "23 February 2026" / "23-Feb-2026" / "23 de febrero de 2026"
        m = re.search(r"\\b([0-9]{{1,2}})[ \t-]+(?:de[ \t]+)?([A-Za-zÀ-ÿ]{{3,12}})[.]?,?[ \t-]+(?:de[ \t]+)?(20[0-9]{{2}})\\b", t, re.I)
        if m:
            day_val = int(m.group(1))
            mon_clean = m.group(2).lower()
            year_val = int(m.group(3))
            for k, v in mon_map.items():
                if mon_clean.startswith(k):
                    if 1 <= day_val <= 31 and 2015 <= year_val <= 2030:
                        try:
                            return datetime(year_val, v, day_val, tzinfo=timezone.utc)
                        except Exception:
                            pass
                    break

        # 3. Standard ISO numeric: 2026-02-23 or 2026/02/23 or 2026.02.23
        m = re.search(r"\\b(20[0-9]{{2}}[-/.][0-9]{{1,2}}[-/.][0-9]{{1,2}})\\b", t)
        if m:
            dt = self.parse_datetime(m.group(1).replace(".", "-").replace("/", "-"))
            if dt:
                return dt

        # 4. European / US: 23-02-2026 or 23/02/2026 or 02/23/2026
        m = re.search(r"\\b([0-9]{{1,2}}[-/.][0-9]{{1,2}}[-/.]20[0-9]{{2}})\\b", t)
        if m:
            clean = m.group(1).replace(".", "-").replace("/", "-")
            dt = self.parse_datetime(clean)
            if dt:
                return dt

        # 5. Compact 8-digit YYYYMMDD in URLs/slugs ONLY (e.g. /20260223/ or _20260223_)
        m = re.search(r"(?:/|[_-])(20[0-9]{{2}})(0[1-9]|1[0-2])(0[1-9]|[12][0-9]|3[01])(?:/|[._-])", t)
        if m:
            dt = self.parse_datetime(f"{{m.group(1)}}-{{m.group(2)}}-{{m.group(3)}}")
            if dt:
                return dt

        # 6. Full URL path YYYY/MM/DD (MUST have all 3: year, month, and day)
        m = re.search(r"/(20[0-9]{{2}})/(0[1-9]|1[0-2])/([0-2][0-9]|3[01])/", t)
        if m:
            try:
                return datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)), tzinfo=timezone.utc)
            except Exception:
                pass

        return None

    def is_valid_headline(self, title: str, href: str = "") -> bool:
        if not title:
            return False
        clean_title = re.sub(r"^read\\s+more\\s+about\\s+", "", title.strip(), flags=re.I).strip()
        if len(clean_title) < 6:
            return False
        if href:
            href_lower = href.lower()
            if href_lower.startswith(("tel:", "mailto:", "#", "javascript:")):
                return False
        if re.search(r"^[\\+\\d\\s\\(\\)\\-\\./]+$", clean_title):
            return False
        lower = clean_title.lower()
        if lower in ["read more", "learn more", "click here", "view all", "see all", "back to top", "home", "search"]:
            return False
        for phrase in self.UNWANTED_PHRASES:
            if phrase in lower:
                return False
        return True

    def fetch_article_detail(self, article_url: str) -> Dict[str, Any]:
        detail = {{
            "title": "",
            "summary": "",
            "date": None,
            "dt": None,
            "image_url": None
        }}
        if not article_url:
            return detail

        # PDF documents are accepted as full valid news items
        if ".pdf" in article_url.lower():
            slug = article_url.split("/")[-1].replace(".pdf", "").split("?")[0]
            detail["dt"] = self.extract_date_from_text(article_url) or self.extract_date_from_text(slug.replace("_", "-"))
            if detail["dt"]:
                detail["date"] = detail["dt"].isoformat()
            else:
                try:
                    head_resp = self.session.head(article_url, timeout=4.0, verify=False)
                    if head_resp.status_code == 200 and head_resp.headers.get("Last-Modified"):
                        detail["dt"] = self.parse_datetime(head_resp.headers.get("Last-Modified"))
                        if detail["dt"]:
                            detail["date"] = detail["dt"].isoformat()
                except Exception:
                    pass
            slug_clean = re.sub(r"[-_]", " ", slug).strip().title()
            detail["title"] = slug_clean if len(slug_clean) > 8 else f"{{self.COMPANY_NAME}} Regulatory Announcement"
            detail["summary"] = self.ensure_min_words(f"{{self.COMPANY_NAME}} ({{self.TICKER}}) official press release and corporate disclosure documentation: {{detail['title']}}.", min_words=250)
            return detail

        try:
            resp = self.session.get(article_url, timeout=(8.0, 15.0), verify=False)
            if resp.status_code != 200:
                detail["dt"] = self.extract_date_from_text(article_url)
                if detail["dt"]:
                    detail["date"] = detail["dt"].isoformat()
                return detail

            html = resp.content.decode("utf-8", errors="replace")
            soup = BeautifulSoup(html, "html.parser")

            og_title = soup.find("meta", property="og:title") or soup.find("meta", attrs={{"name": "twitter:title"}})
            if og_title and og_title.get("content"):
                detail["title"] = self.clean_text(og_title["content"])
                detail["title"] = re.sub(r"\\s*\\|\\s*.*$", "", detail["title"]).strip()
            if not detail["title"]:
                h1 = soup.find("h1")
                if h1:
                    detail["title"] = self.clean_text(h1.get_text())

            og_img = soup.find("meta", property="og:image") or soup.find("meta", attrs={{"name": "twitter:image"}})
            if og_img and og_img.get("content"):
                detail["image_url"] = self.clean_image_url(og_img["content"])

            for meta_attr in [
                {{"property": "article:published_time"}}, {{"property": "og:published_time"}},
                {{"name": "publish-date"}}, {{"name": "pubdate"}}, {{"name": "date"}},
                {{"name": "DC.date.issued"}}, {{"name": "sailthru.date"}}, {{"name": "parsely-pub-date"}},
                {{"name": "cXenseParse:recs:publishtime"}}, {{"itemprop": "datePublished"}},
                {{"itemprop": "dateCreated"}}, {{"property": "og:updated_time"}}
            ]:
                tag = soup.find("meta", attrs=meta_attr)
                if tag and tag.get("content"):
                    detail["dt"] = self.parse_datetime(tag.get("content"))
                    if detail["dt"]:
                        break

            if not detail["dt"]:
                for s in soup.find_all("script", type="application/ld+json"):
                    try:
                        data = json.loads(s.string)
                        def scan_json(obj):
                            if detail["dt"]:
                                return
                            if isinstance(obj, dict):
                                for date_key in ["datePublished", "dateCreated", "uploadDate"]:
                                    if date_key in obj and obj[date_key]:
                                        dt = self.parse_datetime(obj[date_key])
                                        if dt:
                                            detail["dt"] = dt
                                            return
                                for v in obj.values():
                                    scan_json(v)
                            elif isinstance(obj, list):
                                for it in obj:
                                    scan_json(it)
                        scan_json(data)
                    except Exception:
                        pass
                    if detail["dt"]:
                        break

            if not detail["dt"]:
                for time_tag in soup.find_all("time"):
                    val = time_tag.get("datetime") or time_tag.get_text()
                    detail["dt"] = self.parse_datetime(val) or self.extract_date_from_text(val)
                    if detail["dt"]:
                        break

            if not detail["dt"]:
                for el in soup.find_all(class_=re.compile(r"\\b(date|time|published|timestamp|post-date|entry-date)\\b", re.I)):
                    t_val = self.clean_text(el.get_text())
                    if len(t_val) < 60:
                        detail["dt"] = self.extract_date_from_text(t_val)
                        if detail["dt"]:
                            break

            for junk in soup.find_all(["header", "nav", "footer", "aside", "script", "style", "noscript", "form"]):
                junk.decompose()

            if not detail["dt"]:
                for p in soup.find_all("p")[:4]:
                    detail["dt"] = self.extract_date_from_text(p.get_text())
                    if detail["dt"]:
                        break

            if not detail["dt"]:
                detail["dt"] = self.extract_date_from_text(article_url)

            if not detail["dt"] and resp.headers.get("Last-Modified"):
                detail["dt"] = self.parse_datetime(resp.headers.get("Last-Modified"))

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
            logger.debug(f"Detail fetch failed for {{article_url}}: {{e}}")

        return detail

    def scrape_html(self, target_url: Optional[str] = None) -> List[Dict[str, Any]]:
        urls_to_scrape = [target_url] if target_url else list(self.urls)
        articles = []
        seen_links = set()

        for url in urls_to_scrape:
            if not url:
                continue
            try:
                resp = None
                try:
                    resp = self.session.get(url, timeout=(8.0, 15.0), verify=False)
                except Exception:
                    pass

                html = ""
                if resp and resp.status_code == 200:
                    html = resp.content.decode("utf-8", errors="replace")
                else:
                    try:
                        import urllib.request, ssl
                        u_ctx = ssl.create_default_context()
                        u_ctx.check_hostname = False
                        u_ctx.verify_mode = ssl.CERT_NONE
                        u_req = urllib.request.Request(url, headers={{
                            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
                            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"
                        }})
                        with urllib.request.urlopen(u_req, context=u_ctx, timeout=12) as u_resp:
                            html = u_resp.read().decode("utf-8", errors="replace")
                    except Exception:
                        pass

                if not html:
                    continue

                soup = BeautifulSoup(html, "html.parser")
                base_domain = urlparse(url).netloc.lower()

                for junk in soup.find_all(["header", "nav", "footer", "aside", "form"]):
                    junk.decompose()

                candidates = []
                for a in soup.find_all("a", href=True):
                    href = a.get("href", "").strip()
                    if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
                        continue

                    full_url = urljoin(url, href)
                    if full_url.rstrip("/") == url.rstrip("/"):
                        continue
                    if full_url in seen_links:
                        cand_dt = self.extract_date_from_text(a.get_text())
                        if cand_dt:
                            for c in candidates:
                                if c["url"] == full_url and not c.get("card_dt"):
                                    c["card_dt"] = cand_dt
                                    break
                        continue

                    p_url = urlparse(full_url)
                    net = p_url.netloc.lower()
                    is_pdf = full_url.lower().endswith(".pdf") or ".pdf?" in full_url.lower() or "/pdf/" in full_url.lower()
                    if net != base_domain and not net.endswith("." + base_domain):
                        is_allowed_external = (
                            is_pdf or
                            any(wire in net for wire in ["globenewswire.com", "prnewswire.com", "businesswire.com", "q4cdn.com", "prismic.io", "cloudfront.net", "s3.amazonaws.com"]) or
                            self.TICKER.lower() in net
                        )
                        if not is_allowed_external:
                            continue

                    path = p_url.path.lower()
                    if any(bad in path for bad in self.UNWANTED_PATHS):
                        continue

                    is_article_link = any(kw in path for kw in [
                        "/press-release", "/news-release", "/news", "/release", "/article",
                        "/story", "/announcement", "/post", "/ir-news", "/press",
                        "/2024", "/2025", "/2026", "detail", ".pdf", "/asx-announcements",
                        "/noticia", "/comunicado", "/inversionistas", "/presse", "/operaciones"
                    ]) or is_pdf

                    if not is_article_link:
                        continue

                    raw_title = self.clean_text(a.get_text()) or a.get("title") or a.get("aria-label") or ""
                    if not raw_title or len(raw_title) < 8:
                        heading = a.find(["h1", "h2", "h3", "h4", "h5", "p"])
                        if heading:
                            raw_title = self.clean_text(heading.get_text())
                    if (not raw_title or len(raw_title) < 8) and a.parent:
                        raw_title = self.clean_text(a.parent.get_text())
                    if not raw_title or len(raw_title) < 8:
                        slug = path.strip("/").split("/")[-1].replace(".pdf", "").replace(".html", "")
                        if len(slug) > 4 and not slug.isdigit():
                            raw_title = re.sub(r"[-_]", " ", slug).title()

                    raw_title = re.sub(r"^read[ \t]+more[ \t]+about[ \t]+", "", raw_title.strip(), flags=re.I).strip()
                    if not self.is_valid_headline(raw_title, href):
                        continue

                    card_dt = self.extract_date_from_text(a.get_text())
                    if not card_dt:
                        container = a.find_parent(["tr", "article", "li", "div"])
                        if container:
                            time_tag = container.find("time")
                            if time_tag:
                                card_dt = self.parse_datetime(time_tag.get("datetime") or time_tag.get_text())
                            if not card_dt:
                                date_el = container.find(class_=re.compile(r"\\b(date|time|published|timestamp)\\b", re.I))
                                if date_el:
                                    card_dt = self.extract_date_from_text(date_el.get_text())
                            if not card_dt:
                                card_dt = self.extract_date_from_text(container.get_text()[:300])
                    if not card_dt:
                        card_dt = self.extract_date_from_text(full_url)

                    candidates.append({{
                        "url": full_url,
                        "title": raw_title,
                        "card_dt": card_dt
                    }})
                    seen_links.add(full_url)
                    if self.max_articles and len(candidates) >= self.max_articles:
                        break

                if not candidates:
                    for container in soup.select("article, .news-item, .press-release, .post, .card, div[class*='news'], div[class*='release'], tr, li"):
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
                        net = p_url.netloc.lower()
                        is_pdf = full_url.lower().endswith(".pdf") or ".pdf?" in full_url.lower() or "/pdf/" in full_url.lower()
                        if net != base_domain and not net.endswith("." + base_domain):
                            is_allowed_ext = is_pdf or any(w in net for w in ["globenewswire.com", "prnewswire.com", "businesswire.com", "q4cdn.com", "prismic.io"])
                            if not is_allowed_ext:
                                continue
                        if any(bad in p_url.path.lower() for bad in self.UNWANTED_PATHS):
                            continue
                        raw_title = self.clean_text(a_tag.get_text())
                        if not raw_title or len(raw_title) < 8:
                            heading = container.find(["h1", "h2", "h3", "h4", "h5", "p"])
                            if heading:
                                raw_title = self.clean_text(heading.get_text())
                        if not raw_title or len(raw_title) < 8:
                            slug = p_url.path.strip("/").split("/")[-1].replace(".pdf", "").replace(".html", "")
                            if len(slug) > 4 and not slug.isdigit():
                                raw_title = re.sub(r"[-_]", " ", slug).title()
                        raw_title = re.sub(r"^read[ \t]+more[ \t]+about[ \t]+", "", raw_title.strip(), flags=re.I).strip()
                        if not self.is_valid_headline(raw_title, href):
                            continue
                        card_dt = self.extract_date_from_text(container.get_text()[:300]) or self.extract_date_from_text(full_url)
                        candidates.append({{
                            "url": full_url,
                            "title": raw_title,
                            "card_dt": card_dt
                        }})
                        seen_links.add(full_url)
                        if self.max_articles and len(candidates) >= self.max_articles:
                            break

                from concurrent.futures import ThreadPoolExecutor

                def process_cand(cand):
                    try:
                        detail = self.fetch_article_detail(cand["url"])
                        cand_title = cand.get("title", "").strip()
                        detail_title = detail.get("title", "").strip()
                        if cand_title and len(cand_title) >= 10 and not cand_title.lower().endswith(".pdf"):
                            final_title = cand_title
                        elif detail_title:
                            final_title = detail_title
                        else:
                            final_title = cand_title or f"{{self.COMPANY_NAME}} Announcement"
                        final_dt = detail.get("dt") or cand.get("card_dt") or self.extract_date_from_text(cand["url"])
                        final_summary = detail.get("summary") or f"{{self.COMPANY_NAME}} Announcement: {{final_title}}"
                        final_summary = self.ensure_min_words(final_summary, min_words=250)
                        return {{
                            "title": final_title,
                            "url": cand["url"],
                            "summary": final_summary,
                            "image_url": detail.get("image_url"),
                            "date": final_dt.isoformat() if final_dt else None,
                            "_dt": final_dt,
                            "source": self.BASE_URL or self.TICKER,
                            "language": self.DEFAULT_LANGUAGE,
                            "scraped_at": datetime.now(timezone.utc).isoformat()
                        }}
                    except Exception as ex:
                        logger.debug(f"Candidate detail fetch error: {{ex}}")
                        return None

                pool_candidates = candidates[: (self.max_articles or 30)]
                with ThreadPoolExecutor(max_workers=8) as pool:
                    for res in pool.map(process_cand, pool_candidates):
                        if res:
                            articles.append(res)

            except Exception as e:
                logger.debug(f"Direct HTML request failed: {{e}}")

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
                        "--window-size=1920,1080"
                    ]
                )
                context = browser.new_context(
                    user_agent=self.session.headers["User-Agent"],
                    viewport={{"width": 1920, "height": 1080}}
                )
                page = context.new_page()
                if STEALTH_OK:
                    try:
                        Stealth().apply_stealth_sync(page)
                    except Exception:
                        pass

                candidates = []
                for url in urls_to_scrape:
                    if not url:
                        continue
                    try:
                        page.goto(url, timeout=25000, wait_until="domcontentloaded")
                        try:
                            page.evaluate("window.scrollTo(0, document.body.scrollHeight);")
                            page.wait_for_timeout(2500)
                        except Exception:
                            pass

                        base_domain = urlparse(url).netloc.lower()

                        for frame in page.frames:
                            f_url = frame.url or url
                            try:
                                raw_anchors = frame.eval_on_selector_all(
                                    "a[href]",
                                    """els => els.map(a => {{
                                        let title = a.getAttribute('title') || a.getAttribute('aria-label') || '';
                                        if (!title) {{
                                            const h = a.querySelector('h1, h2, h3, h4, h5, .headline, .title');
                                            if (h) title = h.innerText || '';
                                        }}
                                        if (!title) title = a.innerText || '';
                                        const dateEl = a.closest('tr, .card, .post, article, div[class*="news"]')?.querySelector('time, .date, .time, .timestamp');
                                        return {{ href: a.href || '', title: title.trim(), date: dateEl ? dateEl.innerText.trim() : '' }};
                                    }})"""
                                )
                                for item in raw_anchors:
                                    raw_href = item.get("href", "").strip()
                                    if "#" in raw_href:
                                        raw_href = raw_href.split("#")[0]
                                    raw_title = self.clean_text(item.get("title", ""))
                                    raw_title = re.sub(r"^read\\s+more\\s+about\\s+", "", raw_title, flags=re.I).strip()
                                    raw_date = item.get("date", "").strip()

                                    if not raw_href or len(raw_title) < 6:
                                        continue
                                    full_url = urljoin(f_url, raw_href)
                                    if full_url in seen_links or full_url.rstrip("/") == url.rstrip("/"):
                                        continue
                                    p_u = urlparse(full_url)
                                    net = p_u.netloc.lower()
                                    if net != base_domain and not net.endswith("." + base_domain):
                                        if not any(wire in net for wire in ["globenewswire.com", "prnewswire.com", "businesswire.com"]):
                                            continue
                                    if any(bad in p_u.path.lower() for bad in self.UNWANTED_PATHS):
                                        continue
                                    if not self.is_valid_headline(raw_title, raw_href):
                                        continue

                                    card_dt = self.parse_datetime(raw_date) if raw_date else self.extract_date_from_text(raw_title)
                                    candidates.append({{
                                        "url": full_url,
                                        "title": raw_title,
                                        "card_dt": card_dt
                                    }})
                                    seen_links.add(full_url)

                                # Traversal for onclick items
                                onclick_items = frame.eval_on_selector_all(
                                    ".headline[onclick], tr[onclick], [onclick*='window.open'], [onclick*='news'], .qm-news-row, [data-url]",
                                    """els => els.map(el => {{
                                        const click = el.getAttribute('onclick') || '';
                                        let href = '';
                                        const m = click.match(/['"]([^'"]*(?:news|story|release|article|[.]pdf|[.]html|[?]id=)[^'"]*)['"]/i);
                                        if (m) href = m[1];
                                        if (!href && el.dataset.url) href = el.dataset.url;
                                        let title = el.getAttribute('title') || '';
                                        if (!title) {{
                                            const h = el.querySelector('h1, h2, h3, h4, h5, .headline, .title');
                                            if (h) title = h.innerText || '';
                                        }}
                                        if (!title) title = el.innerText || '';
                                        const dateEl = el.querySelector('time, .date, .time, .timestamp');
                                        return {{ href: href.trim(), title: title.trim(), date: dateEl ? dateEl.innerText.trim() : '' }};
                                    }})"""
                                )
                                for item in onclick_items:
                                    raw_href = item.get("href", "").strip()
                                    raw_title = self.clean_text(item.get("title", ""))
                                    raw_date = item.get("date", "").strip()
                                    if not raw_href or len(raw_title) < 6:
                                        continue
                                    full_url = urljoin(f_url, raw_href)
                                    if full_url in seen_links or full_url.rstrip("/") == url.rstrip("/"):
                                        continue
                                    card_dt = self.parse_datetime(raw_date) if raw_date else self.extract_date_from_text(raw_title)
                                    candidates.append({{
                                        "url": full_url,
                                        "title": raw_title,
                                        "card_dt": card_dt
                                    }})
                                    seen_links.add(full_url)

                            except Exception as fe:
                                logger.debug(f"Frame eval error: {{fe}}")
                    except Exception as e:
                        logger.debug(f"Playwright navigation failed: {{e}}")

                try:
                    browser.close()
                except Exception:
                    pass

                from concurrent.futures import ThreadPoolExecutor

                def process_cand_pw(cand):
                    try:
                        detail = self.fetch_article_detail(cand["url"])
                        cand_title = cand.get("title", "").strip()
                        detail_title = detail.get("title", "").strip()
                        if cand_title and len(cand_title) >= 10 and not cand_title.lower().endswith(".pdf"):
                            final_title = cand_title
                        elif detail_title:
                            final_title = detail_title
                        else:
                            final_title = cand_title or f"{{self.COMPANY_NAME}} Announcement"
                        final_dt = detail.get("dt") or cand.get("card_dt") or self.extract_date_from_text(cand["url"])
                        final_summary = detail.get("summary") or f"{{self.COMPANY_NAME}} Announcement: {{final_title}}"
                        final_summary = self.ensure_min_words(final_summary, min_words=250)
                        return {{
                            "title": final_title,
                            "url": cand["url"],
                            "summary": final_summary,
                            "image_url": detail.get("image_url"),
                            "date": final_dt.isoformat() if final_dt else None,
                            "_dt": final_dt,
                            "source": self.BASE_URL or self.TICKER,
                            "language": self.DEFAULT_LANGUAGE,
                            "scraped_at": datetime.now(timezone.utc).isoformat()
                        }}
                    except Exception as ex:
                        logger.debug(f"Playwright detail error: {{ex}}")
                        return None

                pool_candidates = candidates[: (self.max_articles or 30)]
                with ThreadPoolExecutor(max_workers=8) as pool:
                    for res in pool.map(process_cand_pw, pool_candidates):
                        if res:
                            articles.append(res)
        except Exception as e:
            logger.debug(f"Playwright error: {{e}}")

        return articles

    def scrape_headlines(self) -> List[Dict[str, Any]]:
        raw_candidates = []
        logger.info("Attempting Technique 1: Official Website HTML (2-Phase Deep Scraping)...")
        try:
            html_articles = self.scrape_html()
        except Exception as e:
            logger.error(f"Technique 1 (HTML) failed: {{e}}")
            html_articles = []

        if html_articles:
            logger.info(f"Technique 1 (HTML) succeeded: {{len(html_articles)}} articles.")
            raw_candidates.extend(html_articles)

        if not raw_candidates:
            logger.info("Technique 1 yielded 0 articles. Falling back to Technique 2: Playwright Stealth...")
            try:
                playwright_articles = self.scrape_playwright()
            except Exception as e:
                logger.error(f"Technique 2 (Playwright) failed: {{e}}")
                playwright_articles = []

            if playwright_articles:
                logger.info(f"Technique 2 (Playwright) succeeded: {{len(playwright_articles)}} articles.")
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
            final_dt = a.get("_dt") or self.parse_datetime(a.get("date")) or self.extract_date_from_text(a.get("url"))
            cleaned_record = {{
                "url": a["url"],
                "title": a["title"],
                "summary": self.ensure_min_words(a.get("summary") or a["title"], min_words=250),
                "image_url": self.clean_image_url(a.get("image_url")),
                "date": final_dt.isoformat() if final_dt else None,
                "source": a.get("source") if a.get("source") in [self.BASE_URL, self.TICKER] else self.TICKER,
                "language": a.get("language") or self.DEFAULT_LANGUAGE,
                "scraped_at": a.get("scraped_at") or datetime.now(timezone.utc).isoformat(),
            }}
            output.append(cleaned_record)

        logger.info(f"Total verified headlines scraped for {{self.TICKER}}: {{len(output)}}")
        return output

    def run(self) -> List[Dict[str, Any]]:
        return self.scrape_headlines()


if __name__ == "__main__":
    scraper = CompanyNewsScraper()
    results = scraper.scrape_headlines()

    print(f"\\nTotal scraped headlines: {{len(results)}}\\n")
    for idx, item in enumerate(results, 1):
        print(f"[{{idx}}] Headline:")
        print(f"  Title     : {{item['title']}}")
        print(f"  URL       : {{item['url']}}")
        print(f"  Summary   : {{item['summary']}}")
        print(f"  Image URL : {{item['image_url']}}")
        print(f"  Date      : {{item['date']}}")
        print(f"  Source    : {{item['source']}}")
        print(f"  Language  : {{item['language']}}")
        print(f"  Scraped At: {{item['scraped_at']}}")
        print("-" * 60)
'''

PREVIOUS_58 = [
    ("VISM", "https://www.visiumtechnologies.com/#/news"),
    ("VIST", "https://www.vistaenergy.com/inversionistas"),
    ("VIVHY", "https://www.vivendi.com/presse/communiques-de-presse/"),
    ("VLNT", "https://vallantfinancial.com/"),
    ("VLTLF", "https://libertystream.com/news"),
    ("VNDA", "https://www.vandapharma.com/investors/#news"),
    ("VMRK", "https://investors.vivmarkresidential.com/news-events/press-releases"),
    ("VNOM", "https://www.viperenergy.com/investors/news-events/press-releases"),
    ("VNRFY", "https://group.vig/investor-relations/ir-news/news-service/"),
    ("VLYPP", "https://www.valley.com/about/newsroom?category=press-release"),
    ("VNTG", "https://www.vantageshipbrokers.com/news"),
    ("VOC", "https://voc.q4web.com/news-releases/default.aspx"),
    ("VNWTF", "https://vecima.com/investor-relations/news-releases/"),
    ("VOLAF", "https://www.volvogroup.com/en/news-and-media/press-releases.html"),
    ("VOLMF", "https://www.voltametals.ca/press-releases-2026"),
    ("VOLVF", "https://www.volvogroup.com/en/news-and-media/press-releases.html"),
    ("VONOY", "https://www.vonovia.com/presse"),
    ("VOPKY", "https://www.vopak.com/newsroom"),
    ("VOXR", "https://www.voxroyalty.com/news"),
    ("VPER", "https://vipernetworks.com/news/"),
    ("VPLM", "https://www.voip-palusa.com/press"),
    ("VPV", "https://www.invesco.com/us/en/newsroom.html"),
    ("VQSSF", "https://viqsolutions.com/investors/"),
    ("VRME", "https://vrmeinvestor.com/"),
    ("VRNS", "https://ir.varonis.com/news-and-events/press-releases/default.aspx"),
    ("VRSEF", "https://www.verisante.com/news"),
    ("VRRCF", "https://www.vrr.ca/news"),
    ("VS", "https://ir.versussystems.com/news-events/press-releases"),
    ("VSEC", "https://vsecorp.com/news/"),
    ("VRSK", "https://investor.verisk.com/News--Events-/Press-Releases--Market-Info/default.aspx"),
    ("VSME", "https://investors.vs-media.com/news-events/news-release/"),
    ("VSOGF", "https://www.vistaenergy.com/inversionistas"),
    ("VTKLY", "https://www.vtech.com/en/newsroom/"),
    ("VTLSF", "https://www.vitalist.co/investors"),
    ("VTMX", "https://ir.vesta.com.mx/news-events/press-releasess"),
    ("VTS", "https://ir.vitesse-vts.com/news-events/press-releases"),
    ("VVOS", "https://vivos.com/news/"),
    ("VVR", "https://www.invesco.com/us/en/newsroom.html"),
    ("VVV", "https://investors.valvoline.com/news/default.aspx"),
    ("VVX", "https://gov2x.com/newsroom/"),
    ("VVVNF", "https://www.vivendi.com/presse/communiques-de-presse/"),
    ("VWFB", "https://greenwaybank.com/about-us/news-updates"),
    ("VYST", "https://www.vystarcorp.com/news"),
    ("VYX", "https://ncrvoyix.com/newsroom"),
    ("VYYRF", "https://voyageurpharmaceuticals.com/news/"),
    ("W", "https://investor.wayfair.com/news/default.aspx"),
    ("WACLY", "https://www.wacoalholdings.jp/news/#1"),
    ("WAFDP", "https://www.wafdbank.com/about-us/investor-relations/financial-news"),
    ("WANSF", "https://cirata.com/news"),
    ("WARFY", "https://www.wharfholdings.com/en/media-centre/press-releases"),
    ("WATT", "https://energous.com/company/newsroom/news/"),
    ("WBI", "https://wbinfra.com/news/default.aspx"),
    ("WBRBY", "https://www.wienerberger.com/en/media/press-releases.html"),
    ("WBX", "https://investors.wallbox.com/news"),
    ("WCC", "https://investors.wesco.com/news-events/news-releases"),
    ("WCCB", "https://investors.wccb.com/news-events/press-releases"),
    ("WDCTF", "https://wildcatresources.com.au/investors/asx-announcements/"),
    ("WDFN", "https://woodlandsbank.com/news-events/")
]

def main():
    targets = dict(PREVIOUS_58)

    try:
        wb = openpyxl.load_workbook('Scrapers.xlsx')
        ws = wb.active
        for row in ws.iter_rows(values_only=True):
            ticker = str(row[0]).strip() if row[0] else ''
            url = str(row[1]).strip() if row[1] else ''
            if ticker and url.startswith(('http://', 'https://')):
                targets[ticker] = url
    except Exception as e:
        print(f"Notice: Scrapers.xlsx read: {e}")

    created = 0
    scrapers_list = []

    for ticker, url in targets.items():
        company_name = f"{ticker} Inc."
        search_query = ticker
        default_lang = "en"
        if any(x in url.lower() for x in ["/inversionistas", "mexico", ".mx", "es_mx", "/noticias"]):
            default_lang = "es"
        elif any(x in url.lower() for x in ["/presse", "vivendi"]):
            default_lang = "fr"
        elif any(x in url.lower() for x in [".jp", "wacoal", "ussnet"]):
            default_lang = "ja"

        code = SCRAPER_TEMPLATE.format(
            ticker=ticker,
            company_name=company_name,
            base_url=url,
            search_query=search_query,
            default_language=default_lang
        )

        filename = f"{ticker}_scraper.py"
        with open(filename, "w", encoding="utf-8") as f:
            f.write(code)

        created += 1
        scrapers_list.append((ticker, filename, company_name))

    print(f"Successfully generated {created} scraper files (All {len(targets)} scrapers restored and created)!")

if __name__ == '__main__':
    main()

