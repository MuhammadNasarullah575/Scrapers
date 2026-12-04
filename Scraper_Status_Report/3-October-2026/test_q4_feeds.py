import urllib.request
import json
from curl_cffi import requests
from bs4 import BeautifulSoup

q4_sites = [
    ("COST", "https://investor.costco.com"),
    ("DRI", "https://investor.darden.com"),
    ("IR", "https://investors.irco.com"),
    ("BIIB", "https://investors.biogen.com"),
    ("SPG", "https://investors.simon.com")
]

endpoints = [
    "/feed/PressRelease.xml",
    "/feed/NewsRelease.xml",
    "/feed/rss.xml",
    "/news/news-releases/default.aspx",
    "/feed/PressRelease.json",
    "/Services/PressReleaseService.svc/GetPressReleaseList",
    "/api/PressRelease/GetPressReleaseList"
]

headers = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"
}

for ticker, base in q4_sites:
    print(f"\n=== Testing {ticker} ({base}) ===")
    for ep in endpoints:
        test_url = base + ep
        try:
            r = requests.get(test_url, headers=headers, impersonate="chrome120", timeout=8)
            print(f"  {ep} => Status: {r.status_code}, Length: {len(r.text)}, Content-Type: {r.headers.get('content-type', '')[:30]}")
            if r.status_code == 200 and ("<item>" in r.text or "<entry>" in r.text or "<rss" in r.text or "xml" in r.headers.get('content-type', '')):
                print(f"    --> FOUND WORKING RSS FEED for {ticker}! items count: {r.text.count('<item>')}")
        except Exception as e:
            # Try urllib as fallback
            try:
                req = urllib.request.Request(test_url, headers=headers)
                with urllib.request.urlopen(req, timeout=8) as resp:
                    data = resp.read()
                    print(f"  (urllib) {ep} => Status: {resp.status}, Length: {len(data)}")
            except Exception as e2:
                print(f"  {ep} => Err: {e} | urllib err: {e2}")
