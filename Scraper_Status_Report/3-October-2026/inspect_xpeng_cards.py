import sys
from playwright.sync_api import sync_playwright
from playwright_stealth import Stealth
from bs4 import BeautifulSoup

sys.stdout.reconfigure(encoding='utf-8', errors='replace')

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    page = browser.new_page()
    Stealth().apply_stealth_sync(page)
    page.goto("https://www.xpeng.com/news", wait_until="domcontentloaded", timeout=25000)
    page.wait_for_timeout(5000)

    soup = BeautifulSoup(page.content(), 'html.parser')
    
    # print text of elements that have news images or text
    print("\n--- Card inspection ---")
    cards = soup.find_all(lambda tag: tag.name in ['div', 'article', 'li'] and any('news' in str(c).lower() for c in tag.get('class', [])))
    print("Found news-classed tags:", len(cards))
    for c in cards[:10]:
        print(f"Tag: {c.name}, classes: {c.get('class')}")
        # print child links
        for a in c.find_all('a'):
            print(f"   a text: '{a.get_text(strip=True)[:50]}' href: {a.get('href')}")
        # print any text inside
        txt = c.get_text(" | ", strip=True)
        if len(txt) > 20:
            print(f"   text: {txt[:100]}")

    # Let's also check all clickable links or items with onClick
    print("\n--- All links on page ---")
    for a in soup.find_all('a'):
        t = a.get_text(strip=True)
        h = a.get('href', '')
        if len(t) > 15:
            print(f"Link: {t[:60]} => {h}")

    browser.close()
