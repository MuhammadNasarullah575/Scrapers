from curl_cffi import requests
import json
import re

url = "https://investor.darden.com/feed/PressRelease.svc/GetPressReleaseList?LanguageId=1&bodyType=0&pressReleaseDateFilter=3&categoryId=00000000-0000-0000-0000-000000000000&pageSize=-1&pageNumber=0&tagList=&includeTags=true&year=-1&excludeSelection=1"
r = requests.get(url, impersonate="chrome120")
data = r.json().get("GetPressReleaseListResult", [])
print("Total items:", len(data))
for item in data[:3]:
    sb = re.sub(r'<[^>]+>', ' ', item.get("ShortBody") or "").strip()
    print("Headline:", item.get("Headline"))
    print("ShortBody words:", len(sb.split()), "text snippet:", sb[:120])
    print("---")
