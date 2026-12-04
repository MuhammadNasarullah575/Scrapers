import sys
import json
from playwright.sync_api import sync_playwright
from playwright_stealth import Stealth

sys.stdout.reconfigure(encoding='utf-8', errors='replace')

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    page = browser.new_page()
    Stealth().apply_stealth_sync(page)

    api_calls = []

    def handle_response(response):
        url = response.url
        if any(k in url.lower() for k in ['feed', 'service', 'api', 'pressrelease', 'news', 'q4']):
            if response.status == 200:
                ct = response.headers.get('content-type', '')
                if 'json' in ct or 'xml' in ct or 'javascript' in ct:
                    try:
                        api_calls.append((url, ct, len(response.body())))
                    except:
                        pass

    page.on("response", handle_response)
    print("Loading Ingersoll Rand...")
    page.goto("https://investors.irco.com/news/default.aspx", wait_until="domcontentloaded", timeout=25000)
    page.wait_for_timeout(5000)

    print(f"API calls captured: {len(api_calls)}")
    for u, ct, length in api_calls:
        print(f"  {ct} ({length}b) -> {u}")

    # Check DOM now!
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(page.content(), 'html.parser')
    news_titles = [a.get_text(strip=True) for a in soup.select('.evergreen-news a, .module-news a, .q4-news a, a.module_headline-link, a.news-headline')]
    print(f"News links in rendered DOM: {len(news_titles)}")
    for t in news_titles[:8]:
        print(f"  DOM headline: {t}")

    # Also check any links with href
    all_links = [(a.get_text(strip=True), a['href']) for a in soup.find_all('a', href=True) if '/news/' in a['href'].lower() or 'detail' in a['href'].lower()]
    print(f"All /news/ or detail links: {len(all_links)}")
    for t, h in all_links[:8]:
        print(f"  {t} -> {h}")

    browser.close()
