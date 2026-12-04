import sys
from curl_cffi import requests

sys.stdout.reconfigure(encoding='utf-8', errors='replace')

profiles = [
    "safari15_3", "safari15_5", "safari17_0",
    "firefox99", "firefox109", "firefox117", "firefox120",
    "chrome99", "chrome100", "chrome101", "chrome104", "chrome110", "chrome116", "chrome119",
    "edge99", "edge101"
]

for p in profiles:
    try:
        r = requests.get("https://investors.biogen.com/news/news-releases", impersonate=p, timeout=5)
        print(f"[{p}] Status: {r.status_code}, Length: {len(r.text)}")
        if r.status_code == 200:
            print(f"  SUCCESS with profile {p}!")
            break
    except Exception as e:
        # print error type
        err_msg = str(e)[:60]
        # print(f"[{p}] Err: {err_msg}")
        pass
