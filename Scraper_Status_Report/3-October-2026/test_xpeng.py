import sys
import json
from playwright.sync_api import sync_playwright
from playwright_stealth import Stealth

sys.stdout.reconfigure(encoding='utf-8', errors='replace')

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    page = browser.new_page()
    Stealth().apply_stealth_sync(page)

    urls_called = []
    page.on("response", lambda r: urls_called.append((r.status, r.url)) if any(k in r.url.lower() for k in ['news', 'press', 'article', 'api']) else None)

    print("Navigating to XPeng news...")
    page.goto("https://www.xpeng.com/news", wait_until="domcontentloaded", timeout=25000)
    page.wait_for_timeout(6000)

    print(f"XPeng title: {page.title()}")
    print("Interesting network URLs called:")
    for status, u in urls_called[:15]:
        print(f"  [{status}] {u}")

    from bs4 import BeautifulSoup
    soup = BeautifulSoup(page.content(), 'html.parser')
    cards = soup.select('div[class*="news"], div[class*="card"], div[class*="item"], a[href*="news"]')
    print(f"Card elements found: {len(cards)}")
    for a in soup.find_all('a', href=True):
        if '/news/' in a['href'] or 'article' in a['href']:
            print("  Link:", a.get_text(strip=True)[:50], "=>", a['href'])

    browser.close()
