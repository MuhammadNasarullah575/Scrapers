import sys
from playwright.sync_api import sync_playwright
from playwright_stealth import Stealth
from bs4 import BeautifulSoup
import re

sys.stdout.reconfigure(encoding='utf-8', errors='replace')

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    page = browser.new_page()
    Stealth().apply_stealth_sync(page)
    print("Navigating to ZWS...")
    page.goto("https://zurnelkay.com/press-room/press-releases", wait_until="domcontentloaded", timeout=25000)
    page.wait_for_timeout(4000)
    soup = BeautifulSoup(page.content(), 'html.parser')
    print(f"ZWS PW Title: {page.title()} | Total Links: {len(soup.find_all('a'))}")
    
    # Find all links
    links = []
    for a in soup.find_all('a', href=True):
        t = re.sub(r'\s+', ' ', a.get_text()).strip()
        h = a['href']
        if len(t) > 10 and not any(k in t.lower() for k in ['privacy', 'cookie', 'terms', 'skip', 'contact', 'about us']):
            links.append((t, h))
    print(f"ZWS meaningful links ({len(links)}):")
    for t, h in links[:15]:
        print(f"  {t} => {h}")
    browser.close()
