import sys
import re
from bs4 import BeautifulSoup
from curl_cffi import requests
from playwright.sync_api import sync_playwright
from playwright_stealth import Stealth

sys.stdout.reconfigure(encoding='utf-8', errors='replace')

zero_targets = [
    ("XPNGF", "https://www.xpeng.com/news"),
    ("YATRY", "https://www.yamato-hd.co.jp/english/news/2026/"),
    ("ZWS", "https://zurnelkay.com/press-room/press-releases"),
    ("BIIB", "https://investors.biogen.com/news/news-releases"),
    ("COST", "https://investor.costco.com/news/default.aspx"),
    ("DRI", "https://investor.darden.com/news/default.aspx"),
    ("IR", "https://investors.irco.com/news/default.aspx"),
    ("SPG", "https://investors.simon.com/news-events/press-releases"),
    ("SBMFF", "https://www.en.sbpgroup.com/news-center/")
]

# First check: Why did COST, DRI, IR, ZWS, SBMFF, YATRY get 0 in HTML?
print("=== PART 1: HTML / Requests Inspection ===", flush=True)
for ticker, url in [("COST", "https://investor.costco.com/news/default.aspx"),
                    ("DRI", "https://investor.darden.com/news/default.aspx"),
                    ("IR", "https://investors.irco.com/news/default.aspx"),
                    ("ZWS", "https://zurnelkay.com/press-room/press-releases"),
                    ("SBMFF", "https://www.en.sbpgroup.com/news-center/"),
                    ("YATRY", "https://www.yamato-hd.co.jp/english/news/2026/")]:
    try:
        r = requests.get(url, impersonate="chrome120", timeout=12)
        soup = BeautifulSoup(r.text, 'html.parser')
        links = [(a.get_text(strip=True)[:40], a['href']) for a in soup.find_all('a', href=True) if len(a.get_text(strip=True)) > 8][:8]
        print(f"[{ticker}] Status {r.status_code}, total links: {len(soup.find_all('a'))}", flush=True)
        for t, h in links[:4]:
            print(f"   -> {t} => {h}", flush=True)
    except Exception as e:
        print(f"[{ticker}] Error: {e}", flush=True)

# Second check: Playwright targets (XPNGF, BIIB, SPG)
print("\n=== PART 2: Playwright Inspection ===", flush=True)
with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    for ticker, url in [("XPNGF", "https://www.xpeng.com/news"),
                        ("BIIB", "https://investors.biogen.com/news/news-releases"),
                        ("SPG", "https://investors.simon.com/news-events/press-releases"),
                        ("COST", "https://investor.costco.com/news/default.aspx"),
                        ("DRI", "https://investor.darden.com/news/default.aspx"),
                        ("IR", "https://investors.irco.com/news/default.aspx")]:
        try:
            page = browser.new_page()
            Stealth().apply_stealth_sync(page)
            page.goto(url, wait_until="domcontentloaded", timeout=25000)
            page.wait_for_timeout(3500)
            soup = BeautifulSoup(page.content(), 'html.parser')
            print(f"[{ticker} PW] Title: {page.title()} | Total Links: {len(soup.find_all('a'))}", flush=True)
            news_items = []
            for a in soup.find_all('a', href=True):
                t = re.sub(r'\s+', ' ', a.get_text()).strip()
                h = a['href']
                if len(t) > 15 and not any(k in t.lower() for k in ['privacy', 'cookie', 'terms', 'skip', 'contact', 'about us']):
                    news_items.append((t[:60], h[:80]))
            for t, h in news_items[:4]:
                print(f"   -> {t} => {h}", flush=True)
            page.close()
        except Exception as e:
            print(f"[{ticker} PW] Error: {e}", flush=True)
    browser.close()
