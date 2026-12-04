import sys
from bs4 import BeautifulSoup
from curl_cffi import requests

sys.stdout.reconfigure(encoding='utf-8', errors='replace')
r = requests.get("https://zurnelkay.com/press-room/press-releases", impersonate="chrome120")
soup = BeautifulSoup(r.text, 'html.parser')
# find main or div with id/class containing content
main = soup.find('main') or soup.find('div', id='main-content') or soup.body
print("Text length in body:", len(soup.body.get_text()))
for h in soup.find_all(['h1', 'h2', 'h3', 'h4']):
    print(f"{h.name}: {h.get_text(strip=True)[:60]}")
