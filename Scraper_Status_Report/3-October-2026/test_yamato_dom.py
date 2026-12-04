import sys
from curl_cffi import requests
from bs4 import BeautifulSoup

sys.stdout.reconfigure(encoding='utf-8', errors='replace')

r = requests.get("https://www.yamato-hd.co.jp/english/news/2026/", impersonate="chrome120", timeout=15)
soup = BeautifulSoup(r.text, 'html.parser')

items = []
for a in soup.find_all('a', href=True):
    h = a['href']
    if 'pdf' in h.lower() and 'newsrelease' in h.lower():
        parent = a.find_parent(['li', 'tr', 'dl', 'div'])
        ptxt = parent.get_text(" ", strip=True) if parent else ""
        items.append((a.get_text(strip=True), h, ptxt))

print(f"Total Yamato PDF newsreleases found: {len(items)}")
for title, href, ptxt in items[:5]:
    print(f"Title: {title}\nHref: {href}\nParent text: {ptxt}\n---")
