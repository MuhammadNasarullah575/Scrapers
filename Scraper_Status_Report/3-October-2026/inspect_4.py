import sys
import re
from curl_cffi import requests
from bs4 import BeautifulSoup

sys.stdout.reconfigure(encoding='utf-8', errors='replace')

def inspect(name, url):
    print(f"\n==================== {name} ({url}) ====================")
    r = requests.get(url, impersonate="chrome120", timeout=15)
    soup = BeautifulSoup(r.text, 'html.parser')
    print(f"Status: {r.status_code}, Title: {soup.title.string if soup.title else 'No Title'}")
    
    # print any links containing news, press, article, 2024, 2025, 2026, or detail
    matches = []
    for a in soup.find_all('a', href=True):
        href = a['href'].strip()
        text = re.sub(r'\s+', ' ', a.get_text()).strip()
        matches.append((text, href))
    
    print(f"Total links: {len(matches)}")
    # Print interesting links
    interesting = [m for m in matches if any(k in m[1].lower() for k in ['news', 'press', 'detail', 'article', '202', 'release']) and not m[1].endswith('#')]
    print(f"Interesting links ({len(interesting)}):")
    for t, h in interesting[:15]:
        print(f"   [{t[:40]}] -> {h}")

inspect("ZWS", "https://zurnelkay.com/press-room/press-releases")
inspect("SBMFF", "https://www.en.sbpgroup.com/news-center/")
inspect("YATRY", "https://www.yamato-hd.co.jp/english/news/2026/")
inspect("XPNGF", "https://www.xpeng.com/news")
