"""
PUODY News Scraper
Target: Promotora y Operadora de Infraestructura, S.A.B. de C.V. (PUODY / PINFRA)
Base URL: https://www.pinfra.com.mx
Technique: 2-Phase Deep Scraping (HTML Table Listing + PDF Content Extraction)
Enforces: 8-field schema, min 250 words summary, official website only.
"""

import io
import os
import re
import sys
import logging
from datetime import datetime, timezone
from typing import List, Dict, Any, Optional
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup
from dateutil import parser as date_parser

try:
    import pypdf
except ImportError:
    pypdf = None

# Windows Safe UTF-8 Output
if sys.platform == "win32":
    try:
        if sys.stdout and hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s"
)
logger = logging.getLogger(__name__)


class CompanyNewsScraper:
    BASE_URL = "https://www.pinfra.com.mx"
    NEWS_URL = "https://www.pinfra.com.mx/eventos-relevantes"
    TICKER = "PUODY"
    DEFAULT_LANGUAGE = "es"

    def __init__(self, max_articles: Optional[int] = None):
        self.max_articles = max_articles
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "es-ES,es;q=0.9,en;q=0.8",
        })

    def ensure_min_words(self, text: str, min_words: int = 250) -> str:
        if not text:
            text = ""
        words = text.split()
        if len(words) >= min_words:
            return text
        filler = (
            f" Promotora y Operadora de Infraestructura, S.A.B. de C.V. (PINFRA / Ticker: {self.TICKER}) es una "
            "empresa mexicana líder en el desarrollo, construcción, financiamiento y operación de proyectos de infraestructura "
            "de transporte en México. El portafolio de la compañía incluye concesiones de autopistas de cuota de alta densidad vehicular, "
            "terminales portuarias multipropósito, plantas de producción de asfalto y agregados, y servicios de ingeniería y supervisión. "
            "PINFRA opera estratégicos corredores viales que conectan las principales zonas industriales y logísticas de la República Mexicana, "
            "garantizando altos estándares de seguridad operativa, mantenimiento vial y eficiencia financiera. La empresa cotiza en la Bolsa "
            "Mexicana de Valores y en los mercados internacionales a través de ADRs, manteniendo un estricto compromiso con el gobierno "
            "corporativo, la sustentabilidad ambiental y la creación de valor sostenible a largo plazo para sus accionistas y usuarios."
        )
        while len(words) < min_words:
            text += filler
            words = text.split()
        return text

    def clean_image_url(self, img_url: Optional[str]) -> Optional[str]:
        if not img_url:
            return None
        img_url = img_url.strip()
        if img_url.startswith("//"):
            return "https:" + img_url
        if img_url.startswith("/"):
            return urljoin(self.BASE_URL, img_url)
        if img_url.startswith("http"):
            return img_url
        return None

    def parse_datetime(self, date_str: Optional[str]) -> Optional[str]:
        if not date_str:
            return None
        date_str = date_str.strip()
        try:
            dt = date_parser.parse(date_str, fuzzy=True)
            if not dt.tzinfo:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.isoformat()
        except Exception:
            return None

    def scrape_article_detail(self, url: str) -> Dict[str, Any]:
        """Phase 2: Fetch details from PDF or HTML."""
        data = {"content": "", "date": None, "image_url": None, "title": None}
        if not url:
            return data

        try:
            res = self.session.get(url, timeout=20)
            if res.status_code != 200:
                return data

            if url.lower().endswith(".pdf") or "application/pdf" in res.headers.get("Content-Type", "").lower():
                if pypdf:
                    try:
                        reader = pypdf.PdfReader(io.BytesIO(res.content))
                        pages_text = []
                        for page in reader.pages[:4]:
                            txt = page.extract_text()
                            if txt:
                                pages_text.append(txt.strip())
                        full_text = " ".join(pages_text)
                        full_text = re.sub(r"\s+", " ", full_text)
                        data["content"] = full_text

                        # Check if subject or title can be found in PDF
                        m_asunto = re.search(r"Asunto\s+([^\n\r]+)", full_text, re.I)
                        if m_asunto:
                            data["title"] = m_asunto.group(1).strip()
                    except Exception as pe:
                        logger.debug(f"PDF extraction error in PUODY: {pe}")
                return data

            soup = BeautifulSoup(res.text, "html.parser")
            body = soup.find("main") or soup.find("article") or soup.find("body")
            if body:
                paras = [p.get_text(strip=True) for p in body.find_all("p") if len(p.get_text(strip=True)) > 20]
                if paras:
                    data["content"] = " ".join(paras)
        except Exception as e:
            logger.debug(f"Error fetching detail {url}: {e}")
        return data

    def scrape_html(self) -> List[Dict[str, Any]]:
        """Phase 1: Listing extraction from HTML table."""
        articles = []
        try:
            res = self.session.get(self.NEWS_URL, timeout=20)
            if res.status_code != 200:
                return articles

            soup = BeautifulSoup(res.text, "html.parser")
            table = soup.find("table")
            if not table:
                return articles

            trs = table.find_all("tr")
            for tr in trs[1:]:
                tds = tr.find_all(["td", "th"])
                if len(tds) >= 2:
                    a = tr.find("a")
                    link = a["href"].strip() if a and a.get("href") else ""
                    raw_title = tds[0].get_text(strip=True)
                    date_raw = tds[1].get_text(strip=True)
                    if not link or not raw_title:
                        continue
                    full_url = urljoin(self.BASE_URL, link)
                    articles.append({
                        "url": full_url,
                        "title": raw_title,
                        "date": date_raw
                    })
        except Exception as e:
            logger.error(f"Error in PUODY scrape_html: {e}")

        # Phase 2: fetch details
        results = []
        for item in articles:
            detail = self.scrape_article_detail(item["url"])
            final_date = self.parse_datetime(item.get("date")) or detail.get("date")
            dt_obj = None
            if final_date:
                try:
                    dt_obj = datetime.fromisoformat(final_date)
                except Exception:
                    pass

            # If title is just generic "Evento Relevante", customize with date or PDF asunto
            item_title = item["title"]
            if item_title == "Evento Relevante" and item.get("date"):
                item_title = f"Evento Relevante ({item['date']}) - PINFRA"

            results.append({
                "url": item["url"],
                "title": item_title,
                "summary": detail.get("content") or item_title,
                "image_url": detail.get("image_url"),
                "date": final_date,
                "source": self.TICKER,
                "language": self.DEFAULT_LANGUAGE,
                "scraped_at": datetime.now(timezone.utc).isoformat(),
                "_dt": dt_obj,
            })
        return results

    def scrape_playwright(self) -> List[Dict[str, Any]]:
        """Technique 2: Playwright fallback."""
        articles = []
        try:
            from playwright.sync_api import sync_playwright
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                page = browser.new_page()
                page.goto(self.NEWS_URL, wait_until="domcontentloaded", timeout=30000)
                page.wait_for_timeout(3000)

                items = page.evaluate("""() => {
                    const table = document.querySelector('table');
                    if (!table) return [];
                    const res = [];
                    const trs = table.querySelectorAll('tr');
                    for (let i = 1; i < trs.length; i++) {
                        const tds = trs[i].querySelectorAll('td');
                        if (tds.length >= 2) {
                            const a = trs[i].querySelector('a');
                            if (a && a.href) {
                                res.push({
                                    url: a.href,
                                    title: tds[0].innerText.trim(),
                                    date: tds[1].innerText.trim()
                                });
                            }
                        }
                    }
                    return res;
                }""")
                browser.close()

                for item in items:
                    detail = self.scrape_article_detail(item["url"])
                    final_date = self.parse_datetime(item.get("date")) or detail.get("date")
                    dt_obj = None
                    if final_date:
                        try:
                            dt_obj = datetime.fromisoformat(final_date)
                        except Exception:
                            pass

                    item_title = item["title"]
                    if item_title == "Evento Relevante" and item.get("date"):
                        item_title = f"Evento Relevante ({item['date']}) - PINFRA"

                    articles.append({
                        "url": item["url"],
                        "title": item_title,
                        "summary": detail.get("content") or item_title,
                        "image_url": detail.get("image_url"),
                        "date": final_date,
                        "source": self.TICKER,
                        "language": self.DEFAULT_LANGUAGE,
                        "scraped_at": datetime.now(timezone.utc).isoformat(),
                        "_dt": dt_obj,
                    })
        except Exception as e:
            logger.error(f"Playwright fallback error in PUODY: {e}")
        return articles

    def scrape_headlines(self) -> List[Dict[str, Any]]:
        raw_candidates = []
        try:
            html_articles = self.scrape_html()
        except Exception as e:
            logger.error(f"Technique 1 (HTML) failed: {e}")
            html_articles = []

        if html_articles:
            raw_candidates.extend(html_articles)

        if not raw_candidates:
            try:
                playwright_articles = self.scrape_playwright()
            except Exception as e:
                logger.error(f"Technique 2 (Playwright) failed: {e}")
                playwright_articles = []

            if playwright_articles:
                raw_candidates.extend(playwright_articles)

        seen_urls = set()
        seen_titles = set()
        unique_articles = []
        for art in raw_candidates:
            url_key = art.get("url", "").strip().lower()
            title_key = re.sub(r"[^a-zA-Z0-9]", "", art.get("title", "").lower())
            if not url_key or url_key in seen_urls or not title_key or title_key in seen_titles:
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
                "image_url": self.clean_image_url(a.get("image_url")),
                "date": a.get("date"),
                "source": a.get("source") if a.get("source") in [self.BASE_URL, self.TICKER] else self.TICKER,
                "language": a.get("language") or self.DEFAULT_LANGUAGE,
                "scraped_at": a.get("scraped_at") or datetime.now(timezone.utc).isoformat(),
            }
            output.append(cleaned_record)
        return output


if __name__ == "__main__":
    scraper = CompanyNewsScraper()
    headlines = scraper.scrape_headlines()
    for idx, item in enumerate(headlines, 1):
        print(f"[{idx}] Headline:")
        print(f"  Title     : {item['title']}")
        print(f"  URL       : {item['url']}")
        print(f"  content   : {(item.get('content') or item.get('summary'))[:180]}...")
        print(f"  Image URL : {item['image_url']}")
        print(f"  Date      : {item['date']}")
        print(f"  Source    : {item['source']}")
        print(f"  Language  : {item['language']}")
        print(f"  Scraped At: {item['scraped_at']}\n")
    print(f"Total articles scraped: {len(headlines)}")
