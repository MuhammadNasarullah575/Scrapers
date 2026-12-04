import sys
from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright
from playwright_stealth import Stealth

sys.stdout.reconfigure(encoding='utf-8', errors='replace')

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    page = browser.new_page()
    Stealth().apply_stealth_sync(page)
    page.goto("https://www.xpeng.com/news", wait_until="domcontentloaded", timeout=25000)
    page.wait_for_timeout(5000)

    soup = BeautifulSoup(page.content(), 'html.parser')
    lis = soup.select('li[class*="news_news"]')
    print(f"Total news lis: {len(lis)}")
    if lis:
        first = lis[0]
        print("First li attrs:", first.attrs)
        print("First li HTML:", str(first)[:600])

    # Let's test clicking the first li
    print("\nClicking first li in browser...")
    url_before = page.url
    page.click('li[class*="news_news"]')
    page.wait_for_timeout(3000)
    print("URL after click:", page.url)

    browser.close()
