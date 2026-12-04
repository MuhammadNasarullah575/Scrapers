import sys
from curl_cffi import requests
from curl_cffi.curl import CurlOpt

sys.stdout.reconfigure(encoding='utf-8', errors='replace')

curl_options = {
    CurlOpt.IPRESOLVE: 1,      # CURL_IPRESOLVE_V4 = 1
    CurlOpt.HTTP_VERSION: 2    # CURL_HTTP_VERSION_1_1 = 2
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
            from bs4 import BeautifulSoup
            soup = BeautifulSoup(r.text, 'html.parser')
            print(f"[{ticker}] Title: {soup.title.string if soup.title else ''}")
            links = [(a.get_text(strip=True)[:40], a['href']) for a in soup.find_all('a', href=True) if len(a.get_text(strip=True)) > 15]
            print(f"[{ticker}] Found {len(links)} links:")
            for t, h in links[:5]:
                print(f"   {t} => {h}")
    except Exception as e:
        print(f"[{ticker}] Error: {e}")
