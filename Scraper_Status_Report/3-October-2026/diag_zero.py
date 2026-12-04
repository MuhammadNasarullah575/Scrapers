import sys
import json
import re
from bs4 import BeautifulSoup
from curl_cffi import requests

sys.stdout.reconfigure(encoding='utf-8', errors='replace')

# 1. Investigate COST, DRI, IR
print("--- 1. COST, DRI, IR ---")
for ticker, url in [
    ("COST", "https://investor.costco.com/news/default.aspx"),
    ("DRI", "https://investor.darden.com/news/default.aspx"),
    ("IR", "https://investors.irco.com/news/default.aspx")
]:
    r = requests.get(url, impersonate="chrome120", timeout=15)
    soup = BeautifulSoup(r.text, 'html.parser')
    # Look for news containers or news links
    print(f"\n[{ticker}] Status: {r.status_code}")
    # Check for news modules, article tags, or news links
    links = []
    for a in soup.find_all('a', href=True):
        href = a['href']
        text = a.get_text(strip=True)
        if any(k in href.lower() for k in ['news-details', 'press-release', 'news/default.aspx?view=', 'news/news-details', 'default.aspx?view=']):
            links.append((text, href))
        elif 'default.aspx' in href and len(text) > 20:
            links.append((text, href))
    print(f"Found {len(links)} matching links:")
    for t, h in links[:6]:
        print(f"  {t} => {h}")
    # Also check if there's any Q4 JSON or API call or module classes
    module_classes = [c for div in soup.find_all(class_=True) for c in div['class'] if 'news' in c.lower() or 'press' in c.lower() or 'module' in c.lower()][:10]
    print(f"Sample classes: {set(module_classes)}")

# 2. Investigate ZWS
print("\n--- 2. ZWS ---")
url = "https://zurnelkay.com/press-room/press-releases"
r = requests.get(url, impersonate="chrome120", timeout=15)
soup = BeautifulSoup(r.text, 'html.parser')
print(f"[ZWS] Status: {r.status_code}")
all_links = [(a.get_text(strip=True), a['href']) for a in soup.find_all('a', href=True)]
print(f"ZWS sample links: {[l for l in all_links if len(l[0]) > 10][:8]}")

# 3. Investigate SBMFF
print("\n--- 3. SBMFF ---")
url = "https://www.en.sbpgroup.com/news-center/"
r = requests.get(url, impersonate="chrome120", timeout=15)
soup = BeautifulSoup(r.text, 'html.parser')
print(f"[SBMFF] Status: {r.status_code}")
all_links = [(a.get_text(strip=True), a['href']) for a in soup.find_all('a', href=True)]
print(f"SBMFF sample links: {[l for l in all_links if len(l[0]) > 10][:8]}")

# 4. Investigate YATRY
print("\n--- 4. YATRY ---")
url = "https://www.yamato-hd.co.jp/english/news/2026/"
r = requests.get(url, impersonate="chrome120", timeout=15)
soup = BeautifulSoup(r.text, 'html.parser')
print(f"[YATRY 2026] Status: {r.status_code}")
all_links = [(a.get_text(strip=True), a['href']) for a in soup.find_all('a', href=True)]
print(f"YATRY 2026 links: {[l for l in all_links if len(l[0]) > 10][:8]}")
# Also check YATRY 2025 or index
r25 = requests.get("https://www.yamato-hd.co.jp/english/news/2025/", impersonate="chrome120", timeout=15)
soup25 = BeautifulSoup(r25.text, 'html.parser')
all_links25 = [(a.get_text(strip=True), a['href']) for a in soup25.find_all('a', href=True)]
print(f"YATRY 2025 links: {[l for l in all_links25 if len(l[0]) > 10][:8]}")

# 5. Investigate BIIB and SPG
print("\n--- 5. BIIB & SPG ---")
for ticker, url, feed_urls in [
    ("BIIB", "https://investors.biogen.com/news/news-releases", [
        "https://investors.biogen.com/rss/news-releases.xml",
        "https://investors.biogen.com/rss/news-releases",
        "https://investors.biogen.com/feed/PressRelease.xml",
        "https://investors.biogen.com/news/rss"
    ]),
    ("SPG", "https://investors.simon.com/news-events/press-releases", [
        "https://investors.simon.com/rss/news-releases.xml",
        "https://investors.simon.com/rss/press-releases.xml",
        "https://investors.simon.com/feed/PressRelease.xml",
        "https://investors.simon.com/feed/news-releases"
    ])
]:
    r = requests.get(url, impersonate="chrome120", timeout=15)
    print(f"[{ticker}] Direct status: {r.status_code}")
    for f in feed_urls:
        try:
            rf = requests.get(f, impersonate="chrome120", timeout=8)
            print(f"  Feed {f} => status {rf.status_code}, len={len(rf.text)}")
        except Exception as e:
            print(f"  Feed {f} => err: {e}")

# 6. Investigate XPNGF
print("\n--- 6. XPNGF ---")
r = requests.get("https://www.xpeng.com/news", impersonate="chrome120", timeout=15)
print(f"[XPNGF] curl_cffi status: {r.status_code}, len: {len(r.text)}")
# Check for __NEXT_DATA__ or any embedded json or API
if "__NEXT_DATA__" in r.text:
    print("XPNGF has __NEXT_DATA__!")
for script in BeautifulSoup(r.text, 'html.parser').find_all('script'):
    if script.string and ('press' in script.string or 'article' in script.string or 'news' in script.string):
        print("XPNGF found news in script!")
        break
