# DIAM_scraper.py - Star Diamond Corporation (Ticker: DIAM) News Scraper

import re
import sys
import logging
from datetime import datetime, timezone, timedelta
from typing import List, Dict, Any, Optional
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup
from dateutil import parser as date_parser

try:
    import fitz  
except ImportError:
    fitz = None


# Ensure UTF-8 output on Windows console
if sys.platform == "win32":
    try:
        if sys.stdout and hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


logging.basicConfig(
    level=logging.INFO,
    format="%(levelname)s:%(name)s:%(message)s"
)
logger = logging.getLogger(__name__)


class DIAMScraper:
    """
    Star Diamond Corporation news scraper.

    Website structure:
    - Main news archive:
      https://stardiamondcorp.com/news-media/news/
    - Yearly archive pages:
      https://stardiamondcorp.com/news-media/news/YYYY/
    - News releases are published as PDF files under:
      /_resources/news/YYYY/nr-YYYYMMDD.pdf

    Main workflow:
    1. Discover official news-release PDF URLs from yearly archive pages.
    2. Download each PDF.
    3. Extract the actual headline, publication date and full release content.
    4. Clean and deduplicate records.
    5. Prefer releases from the last 30 days, then fall back to older releases.
    6. Print results to terminal only.
    """

    SITE_NAME = "Star Diamond Corporation"
    TICKER = "DIAM"

    BASE_URL = "https://stardiamondcorp.com"
    NEWS_URL = "https://stardiamondcorp.com/news-media/news/"

    DEFAULT_IMAGE = ""

    def __init__(
        self,
        hours_limit: int = 720,      # 720 hours = 30 days
        max_articles: int = 10,
        archive_years: int = 10
    ):
        self.hours_limit = hours_limit
        self.max_articles = max_articles
        self.archive_years = archive_years

        self.headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/140.0.0.0 Safari/537.36"
            ),
            "Accept": (
                "text/html,application/xhtml+xml,application/xml;"
                "q=0.9,image/avif,image/webp,*/*;q=0.8"
            ),
            "Accept-Language": "en-US,en;q=0.9",
            "Connection": "keep-alive",
        }

        self.session = requests.Session()
        self.session.headers.update(self.headers)

    # ========================================================
    # HELPER METHODS
    # ========================================================

    def clean_text(self, text: Optional[str]) -> str:
        """Clean HTML/text whitespace without rewriting source wording."""
        if not text:
            return ""

        text = str(text)

        if "<" in text and ">" in text:
            try:
                text = BeautifulSoup(
                    text,
                    "html.parser"
                ).get_text(separator=" ", strip=True)
            except Exception:
                text = re.sub(r"<[^>]+>", " ", text)

        text = (
            text.replace("\xa0", " ")
            .replace("\u200b", "")
            .replace("\ufeff", "")
        )

        return re.sub(r"\s+", " ", text).strip()

    def clean_multiline_text(self, text: Optional[str]) -> str:
        """Clean extracted PDF text while preserving paragraph structure."""
        if not text:
            return ""

        text = str(text)
        text = text.replace("\xa0", " ")
        text = text.replace("\u200b", "")
        text = text.replace("\ufeff", "")

        lines = []
        previous_blank = False

        for raw_line in text.splitlines():
            line = re.sub(r"[ \t]+", " ", raw_line).strip()

            # Remove common PDF control/header artifacts.
            if not line:
                if not previous_blank:
                    lines.append("")
                previous_blank = True
                continue

            previous_blank = False
            lines.append(line)

        text = "\n".join(lines)

        # Remove excessive blank lines.
        text = re.sub(r"\n{3,}", "\n\n", text)

        return text.strip()

    def clean_image_url(self, url: Optional[str]) -> str:
        """Return a valid absolute image URL, otherwise empty string."""
        if not url or not isinstance(url, str):
            return ""

        u = url.strip()

        if not u.startswith(("http://", "https://")):
            u = urljoin(self.BASE_URL, u)

        lower = u.lower().split("?")[0].split("#")[0]

        if lower.endswith(".ico") or "favicon" in lower:
            return ""

        # Ignore obvious site branding/logo files.
        if any(
            word in lower
            for word in ["logo", "header-logo", "site-logo", "apple-touch-icon"]
        ):
            return ""

        return u

    def parse_date(self, value: Any) -> Optional[datetime]:
        """Parse a date into timezone-aware UTC datetime."""
        if not value:
            return None

        try:
            value = self.clean_text(str(value))

            dt = date_parser.parse(
                value,
                fuzzy=True,
                tzinfos={
                    "ET": -18000,
                    "EST": -18000,
                    "EDT": -14400,
                    "CT": -21600,
                    "CST": -21600,
                    "CDT": -18000,
                },
            )

            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)

            return dt.astimezone(timezone.utc)

        except Exception:
            return None

    def format_us_date(self, dt: Optional[datetime]) -> str:
        """Convert source publication date to MM/DD/YYYY."""
        if not dt:
            return ""

        return dt.strftime("%m/%d/%Y")

    def is_recent(self, dt: Optional[datetime]) -> bool:
        """Check whether source publication date is inside configured window."""
        if not dt:
            return False

        cutoff = datetime.now(timezone.utc) - timedelta(
            hours=self.hours_limit
        )

        return dt >= cutoff

    def normalize_title(self, title: str) -> str:
        """Normalize title only for duplicate detection."""
        title = self.clean_text(title).lower()
        return re.sub(r"[^a-z0-9]+", "", title)

    def normalize_url(self, url: str) -> str:
        """Normalize URL only for duplicate detection."""
        return url.split("#")[0].strip().lower().rstrip("/")

    # ========================================================
    # METHOD 1: DISCOVER NEWS RELEASE PDFs FROM OFFICIAL ARCHIVES
    # ========================================================

    def scrape_news_listing(self) -> List[Dict[str, Any]]:
        """
        Discover official Star Diamond news-release PDFs.

        The site provides yearly archive pages. The archive contains
        direct links to official PDF news releases, for example:
        /_resources/news/2026/nr-20260914.pdf
        """
        articles = []
        seen_urls = set()

        current_year = datetime.now(timezone.utc).year
        first_year = max(2007, current_year - self.archive_years + 1)

        # Current year -> older years.
        for year in range(current_year, first_year - 1, -1):
            archive_url = f"{self.NEWS_URL}{year}/"

            try:
                logger.info("Checking archive: %s", archive_url)

                response = self.session.get(
                    archive_url,
                    timeout=15
                )

                if response.status_code != 200:
                    logger.warning(
                        "Archive %s returned HTTP %s",
                        year,
                        response.status_code
                    )
                    continue

                soup = BeautifulSoup(
                    response.text,
                    "html.parser"
                )

                for a_tag in soup.find_all("a", href=True):
                    href = a_tag.get("href", "").strip()

                    if not href:
                        continue

                    absolute_url = urljoin(
                        self.BASE_URL,
                        href
                    )

                    parsed = urlparse(absolute_url)

                    # Only official Star Diamond news-release PDFs.
                    if parsed.netloc.lower() != urlparse(self.BASE_URL).netloc.lower():
                        continue

                    if "/_resources/news/" not in parsed.path.lower():
                        continue

                    if not parsed.path.lower().endswith(".pdf"):
                        continue

                    url_key = self.normalize_url(absolute_url)

                    if url_key in seen_urls:
                        continue

                    seen_urls.add(url_key)

                    # Try to get a title from the archive card.
                    title = self.clean_text(
                        a_tag.get_text(" ", strip=True)
                    )

                    # Read nearby card/container text for date/title.
                    container = a_tag

                    for _ in range(4):
                        if container.parent:
                            container = container.parent

                            candidate_text = self.clean_text(
                                container.get_text(" ", strip=True)
                            )

                            # A useful news card usually contains a date.
                            if re.search(
                                r"\b(?:January|February|March|April|May|June|"
                                r"July|August|September|October|November|December)"
                                r"\s+\d{1,2},?\s+\d{4}\b",
                                candidate_text,
                                re.I
                            ):
                                break

                    card_text = self.clean_text(
                        container.get_text(" ", strip=True)
                    )

                    # Source date from archive card, if available.
                    date_match = re.search(
                        r"\b("
                        r"January|February|March|April|May|June|July|August|"
                        r"September|October|November|December"
                        r")\s+\d{1,2},?\s+\d{4}\b",
                        card_text,
                        re.I
                    )

                    dt = (
                        self.parse_date(date_match.group(0))
                        if date_match
                        else None
                    )

                    # If the archive does not expose the date cleanly,
                    # use the official PDF filename as a date hint.
                    if not dt:
                        filename_match = re.search(
                            r"nr-(\d{4})(\d{2})(\d{2})",
                            parsed.path,
                            re.I
                        )

                        if filename_match:
                            try:
                                dt = datetime(
                                    int(filename_match.group(1)),
                                    int(filename_match.group(2)),
                                    int(filename_match.group(3)),
                                    tzinfo=timezone.utc
                                )
                            except ValueError:
                                dt = None

                    # "Read More" is not the article title.
                    title = re.sub(
                        r"\bRead\s*More\b",
                        "",
                        title,
                        flags=re.I
                    ).strip()

                    # If title is only a generic link label, leave it empty.
                    if title.lower() in {
                        "",
                        "read more",
                        "view",
                        "download",
                        "pdf"
                    }:
                        title = ""

                    articles.append({
                        "url": absolute_url,
                        "listing_title": title,
                        "_dt": dt,
                        "_year": year,
                    })

            except requests.RequestException as exc:
                logger.error(
                    "HTTP error on archive %s: %s",
                    year,
                    exc
                )

            except Exception as exc:
                logger.error(
                    "Archive parsing error for %s: %s",
                    year,
                    exc
                )

        logger.info(
            "Official archive discovery extracted %d PDF links.",
            len(articles)
        )

        return articles

    # ========================================================
    # METHOD 2: EXTRACT ARTICLE FROM OFFICIAL PDF
    # ========================================================

    def scrape_article_pdf(
        self,
        item: Dict[str, Any]
    ) -> Optional[Dict[str, Any]]:
        """
        Download an official Star Diamond news-release PDF and extract:
        - actual source headline
        - actual publication date
        - full article/news-release content
        - first meaningful paragraph as summary
        """
        if not fitz:
            logger.error(
                "PyMuPDF is not installed. Install it with: "
                "pip install pymupdf"
            )
            return None

        url = item.get("url", "").strip()

        if not url:
            return None

        try:
            response = self.session.get(
                url,
                timeout=25
            )

            response.raise_for_status()

            content_type = response.headers.get(
                "Content-Type",
                ""
            ).lower()

            # The site uses PDF releases. Accept the PDF even if the
            # server does not return a perfect content-type header.
            if (
                "pdf" not in content_type
                and not url.lower().endswith(".pdf")
            ):
                logger.warning(
                    "Skipping non-PDF response: %s",
                    url
                )
                return None

            document = fitz.open(
                stream=response.content,
                filetype="pdf"
            )

            page_texts = []

            for page in document:
                try:
                    page_texts.append(
                        page.get_text("text")
                    )
                except Exception:
                    continue

            document.close()

            raw_text = "\n".join(page_texts)

            if not raw_text.strip():
                logger.warning(
                    "No text extracted from PDF: %s",
                    url
                )
                return None

            cleaned_text = self.clean_multiline_text(
                raw_text
            )

            # ------------------------------------------------
            # SOURCE DATE
            # ------------------------------------------------

            date_patterns = [
                r"NEWS\s+RELEASE\s+"
                r"([A-Z][a-z]+\s+\d{1,2},\s+\d{4})",

                # NOTE: the month name below is a non-capturing group so
                # that group(1) below returns the FULL "Month Day, Year"
                # string. Previously the month alone was captured, which
                # made parse_date() silently default the missing day/year
                # to today's date.
                r"\b((?:January|February|March|April|May|June|July|August|"
                r"September|October|November|December)"
                r"\s+\d{1,2},\s+\d{4})\b",
            ]

            dt = None

            for pattern in date_patterns:
                match = re.search(
                    pattern,
                    cleaned_text,
                    re.I
                )

                if match:
                    date_value = (
                        match.group(1)
                        if match.lastindex
                        else match.group(0)
                    )

                    dt = self.parse_date(
                        date_value
                    )

                    if dt:
                        break

            # Fallback to archive-derived source date.
            if not dt:
                dt = item.get("_dt")

            if not dt:
                logger.warning(
                    "Could not determine source publication date: %s",
                    url
                )

            # ------------------------------------------------
            # SOURCE TITLE
            # ------------------------------------------------

            title = ""

            lines = [
                self.clean_text(line)
                for line in cleaned_text.splitlines()
            ]

            lines = [
                line for line in lines
                if line
            ]

            # Remove common document header lines first.
            meaningful_lines = []

            for line in lines:
                lower = line.lower()

                if lower in {
                    "news release",
                    "star diamond corporation",
                    "tsx: diam",
                    "tsx diam",
                }:
                    continue

                if re.fullmatch(
                    r"(january|february|march|april|may|june|july|"
                    r"august|september|october|november|december)"
                    r"\s+\d{1,2},\s+\d{4}",
                    line,
                    re.I
                ):
                    continue

                meaningful_lines.append(line)

            # Prefer a line containing common release-title language.
            title_candidates = []

            for line in meaningful_lines[:30]:
                upper = line.upper()

                if len(line) < 20 or len(line) > 300:
                    continue

                if any(
                    marker in upper
                    for marker in [
                        "STAR DIAMOND",
                        "ANNOUNCES",
                        "APPOINTMENT",
                        "RESULTS",
                        "FINANCING",
                        "MEETING",
                        "UPDATE",
                        "AGREEMENT",
                        "COMPLETES",
                        "CLOSES",
                        "ENGAGEMENT",
                        "PROJECT",
                    ]
                ):
                    title_candidates.append(line)

            if title_candidates:
                title = title_candidates[0]

            # Fallback: use the first sensible line.
            if not title:
                for line in meaningful_lines[:30]:
                    if (
                        20 <= len(line) <= 300
                        and not re.search(
                            r"^(phone|email|website|for further information)",
                            line,
                            re.I
                        )
                    ):
                        title = line
                        break

            # NOTE: only a single line is used as the headline. If a PDF
            # wraps the real headline across two lines, just the matched
            # line above becomes the title (no multi-line joining).
            if title:
                title = self.clean_text(title)

            # ------------------------------------------------
            # REMOVE DOCUMENT HEADER + TITLE FROM CONTENT
            # ------------------------------------------------

            content_lines = cleaned_text.splitlines()

            # Locate the first occurrence of the title.
            title_index = -1

            normalized_title = self.normalize_title(
                title
            )

            for i, line in enumerate(content_lines):
                if (
                    normalized_title
                    and self.normalize_title(line) == normalized_title
                ):
                    title_index = i
                    break

            if title_index >= 0:
                body_lines = content_lines[title_index + 1:]
            else:
                body_lines = content_lines

            # Remove leading metadata after headline.
            while body_lines:
                first = self.clean_text(body_lines[0])

                if not first:
                    body_lines.pop(0)
                    continue

                # Common metadata lines.
                if re.fullmatch(
                    r"TSX\s*:?\s*DIAM",
                    first,
                    re.I
                ):
                    body_lines.pop(0)
                    continue

                break

            # ------------------------------------------------
            # REMOVE COMMON PDF FOOTER / DOCUMENT ARTIFACTS
            # ------------------------------------------------

            filtered_lines = []

            for line in body_lines:
                clean_line = self.clean_text(line)

                if not clean_line:
                    filtered_lines.append("")
                    continue

                lower = clean_line.lower()

                # Page numbering/control artifacts.
                if re.fullmatch(
                    r"(page\s+)?\d+\s*(of\s+\d+)?",
                    clean_line,
                    re.I
                ):
                    continue

                if re.fullmatch(
                    r"\d+\s+of\s+\d+",
                    clean_line,
                    re.I
                ):
                    continue

                # Ignore repeated standalone document labels.
                if lower in {
                    "news release",
                    "tsx: diam",
                    "tsx diam",
                }:
                    continue

                filtered_lines.append(clean_line)

            content = self.clean_multiline_text(
                "\n".join(filtered_lines)
            )

            # ------------------------------------------------
            # SUMMARY
            # ------------------------------------------------

            paragraphs = [
                self.clean_text(p)
                for p in re.split(
                    r"\n\s*\n",
                    content
                )
            ]

            paragraphs = [
                p for p in paragraphs
                if p
            ]

            summary = ""

            # First paragraph is generally the actual release lead.
            if paragraphs:
                summary = paragraphs[0]

            # If first paragraph is a table/header artifact, use the
            # first sufficiently meaningful paragraph.
            if len(summary) < 40:
                for paragraph in paragraphs[1:]:
                    if len(paragraph) >= 40:
                        summary = paragraph
                        break

            # ------------------------------------------------
            # SOURCE / LANGUAGE / IMAGE
            # ------------------------------------------------

            return {
                "url": url,
                "title": title,
                "summary": summary,
                "content": content,
                "image_url": self.DEFAULT_IMAGE,
                "date": dt.isoformat() if dt else "",
                "us_date": self.format_us_date(dt),
                "source": self.SITE_NAME,
                "language": "en",
                "scraped_at": datetime.now(
                    timezone.utc
                ).isoformat(),
                "_dt": dt,
            }

        except requests.RequestException as exc:
            logger.error(
                "HTTP/PDF download error for %s: %s",
                url,
                exc
            )
            return None

        except Exception as exc:
            logger.error(
                "PDF extraction error for %s: %s",
                url,
                exc
            )
            return None

    # ========================================================
    # MAIN ORCHESTRATOR: scrape_headlines
    # ========================================================

    def scrape_headlines(self) -> List[Dict[str, Any]]:
        """
        Main scraper.

        1. Discover official Star Diamond news-release PDFs.
        2. Deduplicate URLs.
        3. Sort by source publication date.
        4. Prefer last 30 days.
        5. If fewer than requested, use older official releases.
        6. Open each PDF and extract actual source fields.
        7. Deduplicate again by URL/title.
        8. Return standard records.
        """

        logger.info(
            "Starting %s news scraper...",
            self.SITE_NAME
        )

        candidates = self.scrape_news_listing()

        if not candidates:
            logger.warning(
                "No official news-release PDFs were discovered."
            )
            return []

        # Deduplicate discovered PDF URLs.
        unique_candidates = []
        seen_urls = set()

        for item in candidates:
            url = item.get("url", "")
            key = self.normalize_url(url)

            if not key or key in seen_urls:
                continue

            seen_urls.add(key)
            unique_candidates.append(item)

        # Sort by listing date if available.
        unique_candidates.sort(
            key=lambda x: x.get(
                "_dt",
                datetime.min.replace(tzinfo=timezone.utc)
            ) or datetime.min.replace(tzinfo=timezone.utc),
            reverse=True
        )

        # First try recent releases.
        recent_candidates = [
            item
            for item in unique_candidates
            if self.is_recent(item.get("_dt"))
        ]

        # Smart fallback to older releases if the recent period has
        # fewer records than requested.
        target_count = min(
            self.max_articles,
            10
        )

        selected_candidates = list(
            recent_candidates[:target_count]
        )

        if len(selected_candidates) < target_count:
            selected_urls = {
                self.normalize_url(item["url"])
                for item in selected_candidates
            }

            for item in unique_candidates:
                key = self.normalize_url(
                    item.get("url", "")
                )

                if key in selected_urls:
                    continue

                selected_candidates.append(item)
                selected_urls.add(key)

                if len(selected_candidates) >= target_count:
                    break

        logger.info(
            "Selected %d official releases for PDF extraction.",
            len(selected_candidates)
        )

        # Extract actual article data.
        extracted = []

        for index, item in enumerate(
            selected_candidates,
            start=1
        ):
            logger.info(
                "Extracting release %d/%d: %s",
                index,
                len(selected_candidates),
                item.get("url", "")
            )

            article = self.scrape_article_pdf(item)

            if article:
                extracted.append(article)

        # Sort again using the actual date extracted from source PDF.
        extracted.sort(
            key=lambda x: x.get(
                "_dt",
                datetime.min.replace(tzinfo=timezone.utc)
            ) or datetime.min.replace(tzinfo=timezone.utc),
            reverse=True
        )

        # Final deduplication.
        final = []
        seen_urls = set()
        seen_titles = set()

        for article in extracted:
            url_key = self.normalize_url(
                article.get("url", "")
            )

            title_key = self.normalize_title(
                article.get("title", "")
            )

            if not url_key:
                continue

            if url_key in seen_urls:
                continue

            if title_key and title_key in seen_titles:
                continue

            seen_urls.add(url_key)

            if title_key:
                seen_titles.add(title_key)

            # Remove internal helper field before returning.
            cleaned_record = {
                "url": article.get("url", ""),
                "title": article.get("title", ""),
                "summary": article.get("summary", ""),
                "content": article.get("content", ""),
                "image_url": self.clean_image_url(
                    article.get("image_url", "")
                ),
                "date": article.get("date", ""),
                "us_date": article.get("us_date", ""),
                "source": article.get(
                    "source",
                    self.SITE_NAME
                ),
                "language": article.get(
                    "language",
                    "en"
                ),
                "scraped_at": article.get(
                    "scraped_at",
                    datetime.now(
                        timezone.utc
                    ).isoformat()
                ),
            }

            final.append(cleaned_record)

        logger.info(
            "Total verified headlines scraped for %s: %d",
            self.TICKER,
            len(final)
        )

        return final[:self.max_articles]


# ============================================================
# MAIN EXECUTION
# ============================================================

if __name__ == "__main__":

    scraper = DIAMScraper(
        hours_limit=720,      # 30 days
        max_articles=10,
        archive_years=10
    )

    results = scraper.scrape_headlines()

    print("\n" + "=" * 100)
    print(f"TOTAL ARTICLES SCRAPED: {len(results)}")
    print("=" * 100)

    for i, article in enumerate(results, 1):

        print(f"\n[{i}]")
        print("-" * 100)

        print("URL        :", article.get("url", ""))
        print("TITLE      :", article.get("title", ""))
        print("SUMMARY    :", article.get("summary", ""))
        print("CONTENT    :", article.get("content", ""))
        print("IMAGE_URL  :", article.get("image_url", ""))
        print("US_DATE    :", article.get("us_date", ""))
        print("DATE       :", article.get("date", ""))
        print("SOURCE     :", article.get("source", ""))
        print("LANGUAGE   :", article.get("language", ""))
        print("SCRAPED_AT :", article.get("scraped_at", ""))
        print("-" * 100)
