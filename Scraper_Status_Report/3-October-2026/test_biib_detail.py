from curl_cffi import requests
from bs4 import BeautifulSoup

url = "https://investors.biogen.com/news-releases/news-release-details/biogens-litifilimab-demonstrates-rapid-and-durable-efficacy-new"
r = requests.get(url, impersonate="safari15_3")
soup = BeautifulSoup(r.text, 'html.parser')
print("Status:", r.status_code)
print("h1:", soup.find('h1').get_text(strip=True) if soup.find('h1') else None)
print("date:", soup.select_one('.date, time, .news-date, .published'))
print("body paragraphs:", len(soup.find_all('p')))
for p in soup.find_all('p')[:3]:
    print("  p:", p.get_text(strip=True)[:100])
