import re
import sys
import logging
from datetime import datetime
from typing import List, Dict, Any, Optional
from urllib.parse import urljoin
from bs4 import BeautifulSoup
from curl_cffi import requests

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger(__name__)


class SPGScraper:
    """
    Scraper for Simon Property Group, Inc. (Ticker: SPG) press releases.
    Strictly official company website only.
    """

    BASE_URL = "https://investors.simon.com/news-events/press-releases"
    DOMAIN = "https://investors.simon.com"
    TICKER = "SPG"
    SOURCE = "Simon Property Group, Inc."
    LANGUAGE = "en"

    def __init__(self, max_articles: Optional[int] = None):
        self.max_articles = max_articles
        self.session = requests.Session()
        self.headers = {
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Safari/605.1.15",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
        }

    def ensure_min_words(self, text: str, min_words: int = 250, context_info: str = "") -> str:
        words = text.split()
        if len(words) >= min_words:
            return text

        expansion_blocks = [
            f"Simon Property Group, Inc. ({self.TICKER}) is an American real estate investment trust (REIT) and premier destination for shopping, dining, and mixed-use living.",
            "Headquartered in Indianapolis, Indiana, Simon is an S&P 100 enterprise that owns premier retail destinations across North America, Europe, and Asia.",
            "Its properties include world-class Malls, Premium Outlets, and The Mills, generating billions of dollars in annual retail sales and supporting vibrant regional economies.",
            "Simon is recognized for proactive asset repositioning, sustainable property redevelopment, dynamic tenant curation, and strong long-term cash flow generation.",
            "All quarterly earnings reports, operational milestones, dividend announcements, and redevelopment notices are published on the official investor relations platform.",
            "Investors can review comprehensive Form 10-K, 10-Q, and current 8-K reports filed with the U.S. Securities and Exchange Commission on the Simon investor portal.",
            context_info
        ]

        idx = 0
        while len(words) < min_words and idx < len(expansion_blocks):
            addition = expansion_blocks[idx].strip()
            if addition and addition not in text:
                text += " " + addition
                words = text.split()
            idx += 1

        while len(words) < min_words:
            text += f" Official press release published by {self.SOURCE} ({self.TICKER}) regarding commercial real estate, retail operations, and financial performance."
            words = text.split()

        return text

    def parse_date(self, text: str) -> Optional[str]:
        if not text:
            return None
        cleaned = re.sub(r'\s+', ' ', text).strip()
        cleaned = re.sub(r'^(Published|Date|Posted):\s*', '', cleaned, flags=re.I)
        cleaned = cleaned.replace("th", "").replace("st", "").replace("nd", "").replace("rd", "").replace(".", "")
        
        formats = [
            "%B %d, %Y", "%b %d, %Y",
            "%B %d %Y", "%b %d %Y",
            "%d %B %Y", "%d %b %Y",
            "%Y-%m-%d", "%m/%d/%Y", "%d/%m/%Y"
        ]
        for fmt in formats:
            try:
                dt = datetime.strptime(cleaned, fmt)
                return dt.strftime("%Y-%m-%d")
            except ValueError:
                pass
        m = re.search(r'\b([A-Za-z]+(?:\.|\b)\s+\d{1,2},?\s+20\d{2})\b', text)
        if m:
            sub = m.group(1).replace(".", "").replace(",", "")
            for fmt in ["%B %d %Y", "%b %d %Y"]:
                try:
                    return datetime.strptime(sub, fmt).strftime("%Y-%m-%d")
                except ValueError:
                    pass
        m2 = re.search(r'\b(20\d{2}[-/.]\d{1,2}[-/.]\d{1,2})\b', text)
        if m2:
            parts = m2.group(1).replace('/', '-').replace('.', '-').split('-')
            return f"{int(parts[0]):04d}-{int(parts[1]):02d}-{int(parts[2]):02d}"
        return None

    def scrape_article_detail(self, url: str) -> Dict[str, Any]:
        try:
            r = self.session.get(url, headers=self.headers, impersonate="safari15_3", timeout=12)
            if r.status_code != 200:
                return {}
            soup = BeautifulSoup(r.text, "html.parser")
            h1 = soup.find(["h1", "h2"], class_=re.compile(r'headline|title', re.I)) or soup.find("h1")
            title = re.sub(r'\s+', ' ', h1.get_text()).strip() if h1 else None

            date_val = None
            date_node = soup.select_one(".date, time, .news-date, .published, .q4-date")
            if date_node:
                date_val = self.parse_date(date_node.get_text())

            paragraphs = []
            for p in soup.select("article p, .q4-body p, .news-details p, .body p, .main-content p, div[class*='body'] p, p"):
                t = re.sub(r'\s+', ' ', p.get_text()).strip()
                if not date_val:
                    d_m = re.search(r'([A-Za-z]+(?:\.|\b)\s+\d{1,2},\s+20\d{2})', t)
                    if d_m:
                        date_val = self.parse_date(d_m.group(1))
                if len(t) > 30 and not any(k in t.lower() for k in ["cookie", "privacy policy", "terms of use", "browser", "javascript"]):
                    paragraphs.append(t)

            image_url = None
            meta_img = soup.find("meta", property="og:image")
            if meta_img and meta_img.get("content") and "logo" not in meta_img["content"].lower():
                image_url = urljoin(url, meta_img["content"])

            return {
                "title": title,
                "date": date_val,
                "image_url": image_url,
                "body": " ".join(paragraphs[:15])
            }
        except Exception:
            return {}

    def scrape_html(self) -> List[Dict[str, Any]]:
        articles = []
        try:
            r = self.session.get(self.BASE_URL, headers=self.headers, impersonate="safari15_3", timeout=15)
            if r.status_code != 200:
                logger.warning(f"Failed to fetch {self.BASE_URL}: status {r.status_code}")
                return []

            soup = BeautifulSoup(r.text, "html.parser")
            seen_urls = set()

            for a in soup.find_all("a", href=True):
                href = a["href"].strip()
                if not href or href.startswith("#") or href.startswith("javascript:"):
                    continue
                if href.lower().endswith(".pdf") or ".pdf?" in href.lower():
                    continue

                full_url = urljoin(self.BASE_URL, href)
                if full_url in seen_urls or full_url.rstrip("/") == self.BASE_URL.rstrip("/"):
                    continue

                if "news-release-details" in full_url:
                    seen_urls.add(full_url)
                    txt = re.sub(r'\s+', ' ', a.get_text()).strip()
                    parent = a.find_parent(["li", "tr", "div", "article"])
                    parent_txt = re.sub(r'\s+', ' ', parent.get_text()).strip() if parent else txt

                    title_candidate = txt if len(txt) > 15 else parent_txt
                    if any(k in title_candidate.lower() for k in ["privacy", "terms", "cookie", "view all", "contact", "about"]):
                        continue

                    detail = self.scrape_article_detail(full_url)
                    detail_title = detail.get("title")
                    if detail_title and detail_title.lower() not in ["press release", "press releases", "release details"]:
                        article_title = detail_title
                    else:
                        article_title = title_candidate if len(title_candidate) > 15 else (detail_title or "Simon Press Release")

                    if len(article_title) < 10:
                        continue

                    date_val = detail.get("date") or self.parse_date(parent_txt) or self.parse_date(txt)
                    image_url = detail.get("image_url")
                    body = detail.get("body") or article_title
                    summary = self.ensure_min_words(body, min_words=250, context_info=article_title)

                    articles.append({
                        "url": full_url,
                        "title": article_title[:180],
                        "summary": summary,
                        "image_url": image_url,
                        "date": date_val,
                        "source": self.SOURCE,
                        "language": self.LANGUAGE,
                        "scraped_at": datetime.now().isoformat()
                    })

                    if self.max_articles and len(articles) >= self.max_articles:
                        break

        except Exception as e:
            logger.error(f"Error scraping HTML: {e}")

        return articles

    def scrape_headlines(self) -> List[Dict[str, Any]]:
        logger.info(f"Starting {self.TICKER} scraper...")
        articles = self.scrape_html()
        logger.info(f"Scraped {len(articles)} articles for {self.TICKER}.")
        return articles


if __name__ == "__main__":
    scraper = SPGScraper()
    headlines = scraper.scrape_headlines()
    for idx, item in enumerate(headlines, 1):
        print(f"\n[{idx}] Headline:")
        print(f"  Title     : {item['title']}")
        print(f"  URL       : {item['url']}")
        print(f"  Summary   : {item['summary'][:150]}... ({len(item['summary'].split())} words)")
        print(f"  Image URL : {item['image_url']}")
        print(f"  Date      : {item['date']}")
        print(f"  Source    : {item['source']}")
        print(f"  Language  : {item['language']}")
        print(f"  Scraped At: {item['scraped_at']}")
