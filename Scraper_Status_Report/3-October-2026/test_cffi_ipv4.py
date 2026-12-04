import sys
from curl_cffi import requests
from curl_cffi.curl import CurlOpt

sys.stdout.reconfigure(encoding='utf-8', errors='replace')

# CURL_IPRESOLVE_V4 = 1
curl_options = {
    CurlOpt.IPRESOLVE: 1
}

for ticker, url in [
    ("BIIB", "https://investors.biogen.com/news/news-releases"),
    ("SPG", "https://investors.simon.com/news-events/press-releases")
]:
    try:
        r = requests.get(
            url,
            impersonate="chrome120",
            curl_options=curl_options,
            timeout=10
        )
        print(f"[{ticker}] Status: {r.status_code}, Length: {len(r.text)}")
        if r.status_code == 200:
            print(f"[{ticker}] Title: {r.text[:200]}")
    except Exception as e:
        print(f"[{ticker}] Error: {e}")
