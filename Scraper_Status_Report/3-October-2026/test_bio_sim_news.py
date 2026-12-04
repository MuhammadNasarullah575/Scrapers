import sys
from curl_cffi import requests
from bs4 import BeautifulSoup

sys.stdout.reconfigure(encoding='utf-8', errors='replace')

# 1. Biogen Stories
print("=== Biogen Stories ===")
r = requests.get("https://www.biogen.com/stories.html", impersonate="chrome120")
print("Biogen stories status:", r.status_code)
soup = BeautifulSoup(r.text, 'html.parser')
for a in soup.find_all('a', href=True):
    h = a['href']
    t = a.get_text(strip=True)
    if '/stories/' in h and len(t) > 15:
        print(f"  Biogen story: {t} => {h}")

# 2. Simon Business Media / News
print("\n=== Simon Media / News ===")
for path in ["/media", "/media-experiences-overview"]:
    r = requests.get("https://business.simon.com" + path, impersonate="chrome120")
    print(f"Simon {path} status:", r.status_code)
    soup = BeautifulSoup(r.text, 'html.parser')
    for a in soup.find_all('a', href=True):
        h = a['href']
        t = a.get_text(strip=True)
        if len(t) > 15 and not any(k in t.lower() for k in ['privacy', 'terms', 'cookie', 'experience']):
            print(f"  Simon link: {t} => {h}")
