import sys
from curl_cffi import requests
from bs4 import BeautifulSoup

sys.stdout.reconfigure(encoding='utf-8', errors='replace')

biogen_urls = [
    "https://www.biogen.com/news.html",
    "https://www.biogen.com/company/news-and-media.html",
    "https://media.biogen.com",
    "https://www.biogen.com",
    "https://investors.biogen.com/news-releases",
    "https://investors.biogen.com"
]

print("=== BIOGEN TESTS ===")
for u in biogen_urls:
    try:
        r = requests.get(u, impersonate="chrome120", timeout=8)
        print(f"[{r.status_code}] {u} (len={len(r.text)})")
    except Exception as e:
        print(f"[ERR] {u} -> {e}")

simon_urls = [
    "https://www.simon.com",
    "https://corporate.simon.com",
    "https://business.simon.com",
    "https://investors.simon.com",
    "https://www.simon.com/about_simon/press_releases"
]

print("\n=== SIMON TESTS ===")
for u in simon_urls:
    try:
        r = requests.get(u, impersonate="chrome120", timeout=8)
        print(f"[{r.status_code}] {u} (len={len(r.text)})")
    except Exception as e:
        print(f"[ERR] {u} -> {e}")
