import requests
import json

url = "https://www.accesswire.com/qm/data/getHeadlines.json"
params = {
    "topics": "RGNT",
    "excludeTopics": "None",
    "noSrc": "qmr",
    "src": "pzo,bayaw,prn,bwi,TheNewsWire,nfil,actw,irw,acn,cnw,nwd,glpr,nwmw",
    "thumbnailurl": "true",
    "summary": "true",
    "summLen": "300"
}
headers = {'User-Agent': 'Mozilla/5.0'}
r = requests.get(url, params=params, headers=headers, timeout=10)
data = r.json()
news_blocks = data.get("results", {}).get("news", [])
articles = []
for b in news_blocks:
    items = b.get("newsitem", [])
    if isinstance(items, list):
        articles.extend(items)
    elif isinstance(items, dict):
        articles.append(items)

print(f"Total articles extracted: {len(articles)}")
for i, a in enumerate(articles, 1):
    print(f"[{i}] {a.get('headline')}")
    print(f"    Date: {a.get('datetime')}")
    print(f"    NewsID: {a.get('newsid')}")
    print(f"    Thumb: {a.get('thumbnailurl')}")
