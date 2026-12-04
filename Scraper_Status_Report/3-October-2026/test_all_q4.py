import sys
import json
from curl_cffi import requests

sys.stdout.reconfigure(encoding='utf-8', errors='replace')

domains = [
    ("COST", "https://investor.costco.com"),
    ("DRI", "https://investor.darden.com"),
    ("IR", "https://investors.irco.com"),
    ("ZWS", "https://investors.zurnelkay.com"),
    ("BIIB", "https://investors.biogen.com"),
    ("SPG", "https://investors.simon.com")
]

endpoint = "/feed/PressRelease.svc/GetPressReleaseList?LanguageId=1&bodyType=0&pressReleaseDateFilter=3&categoryId=00000000-0000-0000-0000-000000000000&pageSize=-1&pageNumber=0&tagList=&includeTags=true&year=-1&excludeSelection=1"

for ticker, base in domains:
    url = base + endpoint
    try:
        r = requests.get(url, impersonate="chrome120", timeout=10)
        print(f"\n[{ticker}] Status: {r.status_code}, Length: {len(r.text)}")
        if r.status_code == 200:
            data = r.json()
            items = data.get("GetPressReleaseListResult", [])
            print(f"  --> FOUND {len(items)} PRESS RELEASES via Q4 API for {ticker}!")
            if items:
                first = items[0]
                print(f"  Sample: Title='{first.get('Headline')}', Date='{first.get('PressReleaseDate')}', Link='{first.get('LinkToDetailPage')}'")
    except Exception as e:
        print(f"[{ticker}] Error: {e}")
