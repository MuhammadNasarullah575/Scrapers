import sys
from curl_cffi import requests
from curl_cffi import curl

sys.stdout.reconfigure(encoding='utf-8', errors='replace')

headers = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"
}

for name, val in [
    ("V1_0", getattr(curl.CurlHttpVersion, "V1_0", 1)),
    ("V1_1", getattr(curl.CurlHttpVersion, "V1_1", 2)),
    ("V2_0", getattr(curl.CurlHttpVersion, "V2_0", 3))
]:
    print(f"Testing http_version={name} ({val}) on BIIB:")
    try:
        r = requests.get(
            "https://investors.biogen.com/news/news-releases",
            headers=headers,
            http_version=val,
            timeout=8
        )
        print(f"  Result: status {r.status_code}, len {len(r.text)}")
    except Exception as e:
        print(f"  Err: {e}")
