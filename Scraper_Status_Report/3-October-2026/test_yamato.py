import sys
from curl_cffi import requests
from bs4 import BeautifulSoup

sys.stdout.reconfigure(encoding='utf-8', errors='replace')

r = requests.get("https://www.yamato-hd.co.jp/english/news/", impersonate="chrome120", timeout=15)
soup = BeautifulSoup(r.text, 'html.parser')
print("Yamato /english/news/ total links:", len(soup.find_all('a')))
for a in soup.find_all('a', href=True):
    h = a['href']
    t = a.get_text(strip=True)
    if 'pdf' not in h.lower() and ('detail' in h.lower() or 'article' in h.lower() or '202' in h.lower()):
        print("Non-pdf:", t, "=>", h)
    elif 'pdf' in h.lower() and len(t) > 10:
        print("PDF release:", t[:40], "=>", h)
