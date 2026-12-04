from curl_cffi import requests
from bs4 import BeautifulSoup

url = "https://www.en.sbpgroup.com/news-center/dynamic/25025.html"
r = requests.get(url, impersonate="chrome120")
soup = BeautifulSoup(r.text, 'html.parser')
print("Status:", r.status_code)
print("h1:", soup.find('h1'))
for cls in ['.date', 'time', '.time', '.news-time', '.detail-time']:
    print(cls, soup.select_one(cls))
print("paragraphs:", len(soup.find_all('p')))
for p in soup.find_all('p')[:3]:
    print("  p:", p.get_text(strip=True)[:100])
