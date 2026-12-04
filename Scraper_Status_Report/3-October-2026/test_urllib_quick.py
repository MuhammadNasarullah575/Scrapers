import urllib.request
import ssl

ctx = ssl.create_default_context()

req = urllib.request.Request(
    "https://investors.biogen.com/news-releases",
    headers={"User-Agent": "Mozilla/5.0"}
)
try:
    with urllib.request.urlopen(req, timeout=5, context=ctx) as r:
        print("urllib biogen:", r.status)
except Exception as e:
    print("urllib biogen err:", e)

req2 = urllib.request.Request(
    "https://investors.simon.com/news-events/press-releases",
    headers={"User-Agent": "Mozilla/5.0"}
)
try:
    with urllib.request.urlopen(req2, timeout=5, context=ctx) as r:
        print("urllib simon:", r.status)
except Exception as e:
    print("urllib simon err:", e)
