import sys
from bs4 import BeautifulSoup
from curl_cffi import requests

sys.stdout.reconfigure(encoding='utf-8', errors='replace')
r = requests.get("https://investors.zurnelkay.com", impersonate="chrome120")
soup = BeautifulSoup(r.text, 'html.parser')
for a in soup.find_all('a', href=True):
    h = a['href']
    t = a.get_text(strip=True)
    if any(k in h.lower() for k in ['news', 'press', 'feed']):
        print(f"[{t}] => {h}")
