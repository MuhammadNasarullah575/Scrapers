from curl_cffi import requests
from bs4 import BeautifulSoup

r = requests.get("https://investors.biogen.com/news/news-releases", impersonate="safari15_3")
soup = BeautifulSoup(r.text, 'html.parser')
for a in soup.find_all('a', href=True):
    if 'news-release-details' in a['href']:
        print("A tag:", a)
        parent = a.find_parent(['li', 'tr', 'div', 'article'])
        print("Parent tag name:", parent.name, "Parent classes:", parent.get('class'))
        print("Parent text:", parent.get_text(" | ", strip=True)[:200])
        break
