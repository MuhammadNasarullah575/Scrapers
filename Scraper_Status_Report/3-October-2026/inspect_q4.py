import sys
import re
from bs4 import BeautifulSoup
from curl_cffi import requests

sys.stdout.reconfigure(encoding='utf-8', errors='replace')

r = requests.get("https://investors.irco.com/news/default.aspx", impersonate="chrome120", timeout=15)
soup = BeautifulSoup(r.text, 'html.parser')

print(f"Title: {soup.title.string if soup.title else ''}")
print(f"Total divs: {len(soup.find_all('div'))}")

# Look for module-news or press-release or any headline text
headlines = []
for tag in soup.find_all(class_=re.compile(r'headline|news|press|item|release', re.I)):
    classes = tag.get('class', [])
    text = tag.get_text(strip=True)
    if 20 < len(text) < 150:
        headlines.append((classes, text))

print(f"Found {len(headlines)} headline elements:")
for c, t in headlines[:10]:
    print(f"  Class: {c} -> Text: {t}")

# Look for any scripts that have news json
print("\nChecking scripts for JSON data:")
for s in soup.find_all('script'):
    if s.string and ('pressRelease' in s.string or 'GetPressRelease' in s.string or 'Workflow' in s.string or 'q4' in s.string.lower()):
        print(f"Found interesting script snippet: {s.string[:200]}...")
        break
