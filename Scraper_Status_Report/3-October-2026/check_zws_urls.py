import sys
from bs4 import BeautifulSoup
from curl_cffi import requests

sys.stdout.reconfigure(encoding='utf-8', errors='replace')

for url in [
    "https://zurnelkay.com/press-room",
    "https://investors.zurnelkay.com",
    "https://investors.zurnelkay.com/news-events/press-releases"
]:
    try:
        r = requests.get(url, impersonate="chrome120", timeout=10)
        soup = BeautifulSoup(r.text, 'html.parser')
        print(f"\nURL: {url} -> Status: {r.status_code}, Title: {soup.title.string if soup.title else 'No Title'}")
        links = [(a.get_text(strip=True)[:50], a['href']) for a in soup.find_all('a', href=True) if len(a.get_text(strip=True)) > 15]
        print(f"Links count: {len(links)}")
        for t, h in links[:6]:
            print(f"  {t} => {h}")
    except Exception as e:
        print(f"URL: {url} -> Error: {e}")
