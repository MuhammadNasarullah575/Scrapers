import sys
from playwright.sync_api import sync_playwright
from playwright_stealth import Stealth
from bs4 import BeautifulSoup

sys.stdout.reconfigure(encoding='utf-8', errors='replace')

user_agent = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"

with sync_playwright() as p:
    # Disable HTTP/2 so it uses standard HTTP/1.1!
    browser = p.chromium.launch(
        headless=True,
        args=[
            "--disable-http2",
            "--disable-blink-features=AutomationControlled",
            "--no-sandbox"
        ]
    )
    context = browser.new_context(
        user_agent=user_agent,
        viewport={"width": 1920, "height": 1080},
        locale="en-US"
    )

    for ticker, url in [
        ("BIIB", "https://investors.biogen.com/news/news-releases"),
        ("SPG", "https://investors.simon.com/news-events/press-releases")
    ]:
        print(f"\n--- Testing {ticker} with --disable-http2 ---")
        page = context.new_page()
        Stealth().apply_stealth_sync(page)
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=20000)
            page.wait_for_timeout(3500)
            print(f"[{ticker}] SUCCESS! Title: {page.title()} | URL: {page.url}")
            soup = BeautifulSoup(page.content(), 'html.parser')
            links = []
            for a in soup.find_all('a', href=True):
                t = a.get_text(strip=True)
                h = a['href']
                if len(t) > 15 and not any(k in t.lower() for k in ['cookie', 'privacy', 'terms', 'skip', 'contact']):
                    links.append((t, h))
            print(f"[{ticker}] Found {len(links)} meaningful links:")
            for t, h in links[:6]:
                print(f"   {t[:50]} => {h}")
        except Exception as e:
            print(f"[{ticker}] Error: {e}")
        finally:
            page.close()

    browser.close()
