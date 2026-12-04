import sys
from curl_cffi import requests

sys.stdout.reconfigure(encoding='utf-8', errors='replace')

for u in [
    "https://biogen.gcs-web.com",
    "https://simonpg.gcs-web.com"
]:
    try:
        r = requests.get(u, impersonate="chrome120", timeout=8)
        print(f"[{u}] -> Status: {r.status_code}, Length: {len(r.text)}")
    except Exception as e:
        print(f"[{u}] -> Err: {e}")
