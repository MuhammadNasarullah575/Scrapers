import sys
from curl_cffi import requests
from bs4 import BeautifulSoup

sys.stdout.reconfigure(encoding='utf-8', errors='replace')

# 1. Biogen main site
r_bio = requests.get("https://www.biogen.com", impersonate="chrome120")
soup_bio = BeautifulSoup(r_bio.text, 'html.parser')
print("--- Biogen www.biogen.com links ---")
for a in soup_bio.find_all('a', href=True):
    h = a['href']
    t = a.get_text(strip=True)
    if any(k in h.lower() for k in ['news', 'media', 'press', 'stories', 'article']):
        print(f"[{t}] => {h}")

# 2. Simon business & redirects
r_sim = requests.get("https://www.simon.com/about_simon/press_releases", impersonate="chrome120", allow_redirects=True)
print(f"\n--- Simon redirect URL: {r_sim.url} (status: {r_sim.status_code}) ---")
soup_sim = BeautifulSoup(r_sim.text, 'html.parser')
for a in soup_sim.find_all('a', href=True):
    h = a['href']
    t = a.get_text(strip=True)
    if any(k in h.lower() for k in ['news', 'press', 'release', 'media', 'about']):
        print(f"[{t}] => {h}")

r_biz = requests.get("https://business.simon.com", impersonate="chrome120")
soup_biz = BeautifulSoup(r_biz.text, 'html.parser')
print("\n--- Simon business links ---")
for a in soup_biz.find_all('a', href=True):
    h = a['href']
    t = a.get_text(strip=True)
    if any(k in h.lower() for k in ['news', 'press', 'media']):
        print(f"[{t}] => {h}")
