import sys
import urllib.request
import requests as std_requests
from curl_cffi import requests as cffi_requests
from curl_cffi.curl import CurlOpt

sys.stdout.reconfigure(encoding='utf-8', errors='replace')

headers = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Sec-Ch-Ua": '"Chromium";v="124", "Google Chrome";v="124"',
    "Sec-Ch-Ua-Mobile": "?0",
    "Sec-Ch-Ua-Platform": '"Windows"',
    "Upgrade-Insecure-Requests": "1"
}

targets = [
    ("BIIB", "https://investors.biogen.com/news/news-releases"),
    ("SPG", "https://investors.simon.com/news-events/press-releases")
]

for ticker, url in targets:
    print(f"\n==================== {ticker} ====================")
    
    # 1. Standard python requests
    try:
        r = std_requests.get(url, headers=headers, timeout=10)
        print(f"  [std_requests] Status: {r.status_code}, Length: {len(r.text)}")
    except Exception as e:
        print(f"  [std_requests] Error: {e}")

    # 2. urllib
    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = resp.read()
            print(f"  [urllib] Status: {resp.status}, Length: {len(data)}")
    except Exception as e:
        print(f"  [urllib] Error: {e}")

    # 3. curl_cffi with HTTP 1.1 (CURL_HTTP_VERSION_1_1 = 2)
    try:
        r = cffi_requests.get(url, headers=headers, curl_options={CurlOpt.HTTP_VERSION: 2}, timeout=10)
        print(f"  [curl_cffi HTTP 1.1] Status: {r.status_code}, Length: {len(r.text)}")
    except Exception as e:
        print(f"  [curl_cffi HTTP 1.1] Error: {e}")

    # 4. curl_cffi with safari15_5
    try:
        r = cffi_requests.get(url, impersonate="safari15_5", timeout=10)
        print(f"  [curl_cffi safari15_5] Status: {r.status_code}, Length: {len(r.text)}")
    except Exception as e:
        print(f"  [curl_cffi safari15_5] Error: {e}")

    # 5. Check investor feeds or alternates
    for sub in ["/rss/news-releases.xml", "/feed/PressRelease.xml", "/news/default.aspx"]:
        alt_url = url.split("/news")[0] + sub
        try:
            r = std_requests.get(alt_url, headers=headers, timeout=8)
            print(f"  [std alt {sub}] Status: {r.status_code}, Length: {len(r.text)}")
        except Exception as e:
            pass
