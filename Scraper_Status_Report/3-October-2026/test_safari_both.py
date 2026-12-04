import sys
from curl_cffi import requests
from bs4 import BeautifulSoup

sys.stdout.reconfigure(encoding='utf-8', errors='replace')

for ticker, url in [
    ("BIIB", "https://investors.biogen.com/news/news-releases"),
    ("SPG", "https://investors.simon.com/news-events/press-releases")
]:
    r = requests.get(url, impersonate="safari15_3", timeout=10)
    print(f"[{ticker}] Status: {r.status_code}, Length: {len(r.text)}")
    soup = BeautifulSoup(r.text, 'html.parser')
    print(f"[{ticker}] Title: {soup.title.string if soup.title else ''}")
    links = []
    for a in soup.find_all('a', href=True):
        t = a.get_text(strip=True)
        h = a['href']
        if len(t) > 15 and not any(k in t.lower() for k in ['privacy', 'terms', 'cookie', 'skip', 'contact']):
            links.append((t, h))
    print(f"[{ticker}] Found {len(links)} links:")
    for t, h in links[:6]:
        print(f"   {t[:50]} => {h}")
