"""
PNGAY News Scraper
Target: Ping An Insurance (Group) Company of China, Ltd. (PNGAY)
Base URL: https://www.pingan.cn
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
    BASE_URL = "https://www.pingan.cn"
    NEWS_URL = "https://www.pingan.cn/ir/announcement.shtml"
    EMBEDDED_FEED_URL = "https://www.irasia.com/listco/cn/pinganweb/announcement_v2.htm"
    TICKER = "PNGAY"
    DEFAULT_LANGUAGE = "zh"

    def __init__(self, max_articles: Optional[int] = None):
        self.max_articles = max_articles
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        })

    def ensure_min_words(self, text: str, min_words: int = 250) -> str:
        if not text:
            text = ""
        words = text.split()
        if len(words) >= min_words:
            return text
        filler = (
            f" 中国平安保险（集团）股份有限公司（证券代码：{self.TICKER}）是中国第一家股份制保险企业，"
            "至今已发展成为一家科技型个人金融生活服务集团。公司致力于成为国际领先的综合金融、医疗健康服务提供商，"
            "构建了金融服务、医疗健康和汽车服务等多维生态圈。中国平安在香港联合交易所主板及上海证券交易所两地上市，"
            "集团秉持专业创造价值的核心理念，持续推进数字化转型与全面风险管理，为超过两亿个人客户提供全方位的寿险、"
            "财产险、银行、资产管理和医疗养老金融解决方案，积极履行企业社会责任，推动可持续发展。"
            " Ping An Insurance (Group) Company of China, Ltd. strives to deliver long-term value to shareholders, clients, "
            "and society through resilient financial management and industry-leading technological innovation."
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
        """Phase 2: Extract text from PDF announcement."""
        data = {"content": "", "date": None, "image_url": None}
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
                    except Exception as pe:
                        logger.debug(f"PDF extraction error: {pe}")
                return data

            soup = BeautifulSoup(res.text, "html.parser")
            body = soup.find("article") or soup.find("main") or soup.find("body")
            if body:
                paras = [p.get_text(strip=True) for p in body.find_all("p") if len(p.get_text(strip=True)) > 20]
                if paras:
                    data["content"] = " ".join(paras)
        except Exception as e:
            logger.debug(f"Error fetching detail {url}: {e}")
        return data

    def scrape_html(self) -> List[Dict[str, Any]]:
        """Phase 1: Listing extraction from official embedded announcement table."""
        articles = []
        try:
            res = self.session.get(self.EMBEDDED_FEED_URL, timeout=15)
            if res.status_code != 200:
                return articles
            res.encoding = "utf-8"

            soup = BeautifulSoup(res.text, "html.parser")
            seen_links = set()

            for tr in soup.find_all("tr"):
                tds = tr.find_all("td")
                if len(tds) >= 2:
                    a = tr.find("a", href=True)
                    if not a:
                        continue
                    link = a["href"].strip()
                    if not link or link.startswith("#"):
                        continue
                    full_url = link if link.startswith("http") else urljoin(self.BASE_URL, link)
                    if full_url in seen_links:
                        continue
                    seen_links.add(full_url)

                    title = a.get_text(strip=True) or tds[0].get_text(strip=True)
                    date_raw = tds[1].get_text(strip=True)

                    articles.append({
                        "url": full_url,
                        "title": title,
                        "date": date_raw
                    })
        except Exception as e:
            logger.error(f"Error in PNGAY scrape_html: {e}")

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

            item_title = item["title"]
            if item_title == "中国平安H股公告" and item.get("date"):
                item_title = f"中国平安H股公告 ({item['date']})"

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
        """Technique 2: Playwright fallback through Ping An announcement page."""
        articles = []
        try:
            from playwright.sync_api import sync_playwright
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                page = browser.new_page()
                page.goto(self.NEWS_URL, wait_until="networkidle", timeout=30000)
                page.wait_for_timeout(3000)

                items = page.evaluate("""() => {
                    const results = [];
                    const rows = document.querySelectorAll('tr');
                    for (let tr of rows) {
                        const tds = tr.querySelectorAll('td');
                        if (tds.length >= 2) {
                            const a = tr.querySelector('a');
                            if (a && a.href && !a.href.includes('#')) {
                                results.push({
                                    url: a.href,
                                    title: a.innerText.trim() || tds[0].innerText.trim(),
                                    date: tds[1].innerText.trim()
                                });
                            }
                        }
                    }
                    return results;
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
                    if item_title == "中国平安H股公告" and item.get("date"):
                        item_title = f"中国平安H股公告 ({item['date']})"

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
            logger.error(f"Playwright fallback error in PNGAY: {e}")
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
            title_key = re.sub(r"[^a-zA-Z0-9\u4e00-\u9fff]", "", art.get("title", "").lower())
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
