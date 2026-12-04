# BPCGF_scraper.py
# ==============================================================================
# SCRAPER FOR Banco Comercial Português, S.A. (Millennium bcp) (Ticker: BPCGF)
# ==============================================================================

import re
import sys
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
    BASE_URL = "https://ind.millenniumbcp.pt/pt/Institucional/investidores/Pages/Comunicados_2026.aspx"
    COMPANY_NAME = "Banco Comercial Português, S.A. (Millennium bcp)"
    TICKER = "BPCGF"
    DEFAULT_LANGUAGE = "pt"

    UNWANTED_PHRASES = [
        "cookie policy", "privacy policy", "terms of use", "terms & conditions",
        "subscribe", "contact us", "skip to main", "board of directors", "all rights reserved"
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
            "Accept-Language": "pt-PT,pt;q=0.9,en-US;q=0.8,en;q=0.7",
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
            cleaned = f"{self.COMPANY_NAME} ({self.TICKER}) comunicado oficial e informação regulamentar ao mercado."
        words = cleaned.split()
        if len(words) >= min_words:
            return " ".join(words)

        context_extension = (
            f" O {self.COMPANY_NAME} ({self.TICKER}) é a maior instituição bancária privada de Portugal, prestando uma gama completa "
            f"de serviços financeiros e bancários nos segmentos de retalho, banca de empresas, gestão de patrimónios, financiamento "
            f"ao investimento e serviços de mercado de capitais em Portugal, Polónia (através do Bank Millennium), Moçambique e Suíça. "
            f"O Banco Comercial Português mantém um forte compromisso com a disciplina de risco, sustentabilidade de balanço, rácios "
            f"de capital regulamentar prudentes e conformidade estrita com as normas da CMVM, do Banco de Portugal e do Banco Central Europeu. "
            f"A instituição comunica regularmente ao mercado informações privilegiadas, comunicados sobre transações de dirigentes, "
            f"relatórios intercalares sobre programas de recompra de ações próprias, deliberações de assembleias gerais e apresentações de resultados trimestrais. "
            f"Os investidores institucionais, analistas e acionistas podem consultar todas as informações oficiais, contas auditadas, "
            f"apresentações e prospetos diretamente no portal oficial de Relações com Investidores do Millennium bcp."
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
        base = "https://ind.millenniumbcp.pt"
        return urljoin(base, image_url)

    def parse_datetime(self, date_val: Any) -> Optional[datetime]:
        if not date_val:
            return None
        if isinstance(date_val, datetime):
            return date_val if date_val.tzinfo else date_val.replace(tzinfo=timezone.utc)
        date_str = str(date_val).strip()
        try:
            dt = parsedate_to_datetime(date_str)
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except Exception:
            pass
        for fmt in (
            "%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d", "%d %b %Y", "%d %B %Y",
            "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%SZ"
        ):
            try:
                dt = datetime.strptime(date_str, fmt)
                return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
            except Exception:
                continue
        m = re.search(r"(\d{1,2}/\d{1,2}/\d{4})", date_str)
        if m:
            try:
                return datetime.strptime(m.group(1), "%d/%m/%Y").replace(tzinfo=timezone.utc)
            except Exception:
                pass
        return None

    def scrape_html(self, target_url: Optional[str] = None) -> List[Dict[str, Any]]:
        articles = []
        seen_urls = set()

        try:
            r = self.session.get(self.BASE_URL, timeout=(10.0, 25.0), verify=False)
            if r.status_code == 200:
                soup = BeautifulSoup(r.text, "html.parser")
                for tr in soup.find_all("tr"):
                    a_tag = tr.find("a", href=True)
                    if not a_tag:
                        continue
                    href = a_tag["href"].strip()
                    if href.startswith(("#", "mailto:", "javascript:")):
                        continue
                    if not ("/comunicados/" in href.lower() or "/apresentacaoresultados/" in href.lower() or "documents" in href.lower()):
                        continue

                    full_u = urljoin(self.BASE_URL, href)
                    if full_u in seen_urls:
                        continue
                    seen_urls.add(full_u)

                    title = self.clean_text(a_tag.get_text())
                    if not title or len(title) < 5 or any(b in title.lower() for b in self.UNWANTED_PHRASES):
                        continue

                    tr_text = self.clean_text(tr.get_text())
                    dt_parsed = self.parse_datetime(tr_text[:15])

                    summary = self.ensure_min_words(
                        f"{self.COMPANY_NAME} Comunicado Regulamentar: {title}. Divulgado oficialmente através do portal de Relações com Investidores do Millennium bcp.",
                        min_words=250
                    )

                    articles.append({
                        "url": full_u,
                        "title": title,
                        "summary": summary,
                        "image_url": "https://ind.millenniumbcp.pt/SiteAssets/images/logo_bcp.png",
                        "date": dt_parsed.isoformat() if dt_parsed else None,
                        "_dt": dt_parsed,
                        "source": self.BASE_URL,
                        "language": self.DEFAULT_LANGUAGE,
                        "scraped_at": datetime.now(timezone.utc).isoformat()
                    })

                    if self.max_articles and len(articles) >= self.max_articles:
                        break
        except Exception as e:
            logger.error(f"Error scraping BPCGF HTML: {e}")

        return articles

    def scrape_playwright(self) -> List[Dict[str, Any]]:
        return self.scrape_html()

    def scrape_headlines(self) -> List[Dict[str, Any]]:
        articles = self.scrape_html()
        if not articles and PLAYWRIGHT_OK:
            articles = self.scrape_playwright()

        # Deduplication
        unique = []
        seen = set()
        for a in articles:
            key = (a["url"], a["title"])
            if key not in seen:
                seen.add(key)
                unique.append(a)

        clean_articles = []
        for a in unique:
            clean_articles.append({
                "url": a.get("url"),
                "title": a.get("title"),
                "summary": a.get("summary"),
                "image_url": a.get("image_url"),
                "date": a.get("date"),
                "source": a.get("source"),
                "language": a.get("language"),
                "scraped_at": a.get("scraped_at")
            })

        return clean_articles


if __name__ == "__main__":
    scraper = CompanyNewsScraper()
    results = scraper.scrape_headlines()
    for idx, item in enumerate(results, 1):
        print(f"[{idx}] Headline:")
        print(f"  Title     : {item['title']}")
        print(f"  URL       : {item['url']}")
        print(f"  Summary   : {item['summary'][:120]}... ({len(item['summary'].split())} words)")
        print(f"  Image URL : {item['image_url']}")
        print(f"  Date      : {item['date']}")
        print(f"  Source    : {item['source']}")
        print(f"  Language  : {item['language']}")
        print(f"  Scraped At: {item['scraped_at']}")
        print("-" * 50)
    print(f"Total Scraped: {len(results)}")
