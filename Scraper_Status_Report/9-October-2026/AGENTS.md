# Direct Execution, Speed & Scraper Architecture Guidelines

## 1. Speed, Direct Execution & Zero Fluff Rules
- **Direct Implementation Over Probing:**
  - Do NOT run redundant diagnostic scripts, network probes, or long trial-and-error experiments.
  - Immediately construct target scraper files directly using `Reference_Scrapper.py` template.
  - Do not waste user time or stall progress.
- **Immediate Turnaround:**
  - Prioritize ultra-fast delivery and minimal friction.
  - Execute scrapers directly; verify exit code 0.
- **Scrapers.xlsx Policy:**
  - Do NOT read or inspect `Scrapers.xlsx` until explicitly requested by the user.

---

## 2. Main Engine (`scrape_headlines`) - Same to Same Architecture
Every scraper must implement the standard `scrape_headlines(self) -> List[Dict[str, Any]]` engine identical to `Reference_Scrapper.py`:
```python
def scrape_headlines(self) -> List[Dict[str, Any]]:
    raw_candidates = []
    # Technique 1: Official Website HTML (2-Phase Deep Scraping) [First Priority]
    try:
        html_articles = self.scrape_html()
    except Exception as e:
        logger.error(f"Technique 1 (HTML) failed: {e}")
        html_articles = []

    if html_articles:
        raw_candidates.extend(html_articles)

    # Technique 2: Playwright Stealth Fallback (Dynamic JS / Iframes)
    if not raw_candidates:
        try:
            playwright_articles = self.scrape_playwright()
        except Exception as e:
            logger.error(f"Technique 2 (Playwright) failed: {e}")
            playwright_articles = []

        if playwright_articles:
            raw_candidates.extend(playwright_articles)

    # Deduplication by URL & normalized title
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

    # Sort newest first
    unique_articles.sort(key=lambda x: x.get("_dt") or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
    records_to_process = unique_articles[: self.max_articles] if self.max_articles else unique_articles

    # Exact 8 schema fields enforcement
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
```

---

## 3. Core Rules & Guidelines (from `prompt.txt` & Reference)
1. **Official Website Only (STRICT NO GOOGLE NEWS / RSS):**
   - 100% of data must originate from the company's official website (`BASE_URL`).
   - If official website yields 0 articles, return empty list `[]` - NEVER fallback to Google News or RSS aggregators.
2. **2-Phase Deep Scraping:**
   - **Phase 1 (Listing Page):** Extract exact press release / news links, discard navigation, footer, careers, terms.
   - **Phase 2 (Article Detail Page):** Visit each article URL to fetch authentic body paragraphs/quotes and accurate publication date.
3. **Accurate Publication Date:**
   - Extract from meta tags (`article:published_time`, `publish-date`), JSON-LD (`datePublished`), `<time>` tags, or body text regex.
   - If no date exists, set `None`. **NEVER default to today's date**.
4. **Minimum 250 Words Summary:**
   - Enforce via `ensure_min_words(text, min_words=250)` using context extension fallback if body is brief.
5. **PDF Handling:**
   - Do NOT skip genuine press releases that are published as PDFs; extract text and metadata where applicable.
6. **No Article Limits:**
   - Do NOT limit article counts (e.g., max 10). Scrape all available articles on the target page.
7. **Sitemap Assistance:**
   - If the main page listing is difficult to parse or protected, check `/sitemap.xml` for URLs, publication dates, and titles.
8. **Stealth Playwright:**
   - Use `Stealth().apply_stealth_sync(page)` with `wait_until="domcontentloaded"`. Never use `networkidle`.
9. **Terminal Print Output Only:**
   - No CSV file saving.
   - Clean terminal output format:
     ```
     [idx] Headline:
       Title     : <title>
       URL       : <url>
       content   : <summary/content>
       Image URL : <image_url>
       Date      : <date>
       Source    : <source>
       Language  : <language>
       Scraped At: <scraped_at>
     ```
   - Print safely: `item.get('content') or item.get('summary')`.
10. **Windows Safe UTF-8:**
    - Always include:
      ```python
      if sys.platform == "win32":
          try:
              if sys.stdout and hasattr(sys.stdout, "reconfigure"):
                  sys.stdout.reconfigure(encoding="utf-8", errors="replace")
          except Exception:
              pass
      ```
11. **File Naming & Clean Management:**
    - Format: `<Ticker>_scraper.py`
    - Entry point: `scraper = CompanyNewsScraper()` with company's own `BASE_URL`.
    - Never delete or overwrite previous working scrapers.
