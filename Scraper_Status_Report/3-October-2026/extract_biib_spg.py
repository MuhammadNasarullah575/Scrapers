import sys
from curl_cffi import requests
from bs4 import BeautifulSoup
from urllib.parse import urljoin

sys.stdout.reconfigure(encoding='utf-8', errors='replace')

for ticker, url in [
    ("BIIB", "https://investors.biogen.com/news/news-releases"),
    ("SPG", "https://investors.simon.com/news-events/press-releases")
]:
    print(f"\n==================== {ticker} ====================")
    r = requests.get(url, impersonate="safari15_3", timeout=12)
    soup = BeautifulSoup(r.text, 'html.parser')
    
    releases = []
    for a in soup.find_all('a', href=True):
        href = a['href']
        text = a.get_text(strip=True)
        if any(k in href.lower() for k in ['news-releases/news-release-details', 'news-details', 'press-release', 'release-details']):
            full = urljoin(url, href)
            releases.append((text, full))
        elif len(text) > 25 and ('202' in href or '202' in text or 'news' in href.lower()):
            full = urljoin(url, href)
            releases.append((text, full))

    print(f"[{ticker}] Found {len(releases)} press releases:")
    for t, h in releases[:8]:
        print(f"  {t[:60]} => {h}")
