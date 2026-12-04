import os
import re
import sys
import zipfile
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
import importlib

# Metadata mapping for the 13 valid tickers
TICKER_CONFIGS = {
    'PTBRY': {
        'name': 'PT Bank Negara Indonesia (Persero) Tbk',
        'query': 'Bank Negara Indonesia PTBRY',
        'urls': ['https://www.bni.co.id/en-us/investors/investor-news/information-disclosure']
    },
    'PTKFY': {
        'name': 'PT Kalbe Farma Tbk',
        'query': 'Kalbe Farma',
        'urls': ['https://www.kalbe.co.id/en/news', 'https://www.kalbe.co.id/id/berita']
    },
    'PTKN': {
        'name': 'Primior Inc',
        'query': 'Primior',
        'urls': ['https://primior.com/category/news/']
    },
    'PTMEY': {
        'name': 'PT MNC Asia Holding Tbk',
        'query': 'PT MNC Asia Holding',
        'urls': ['https://www.mnc.co.id/en/news-events/news']
    },
    'PTMLF': {
        'name': 'Pantera Minerals Limited',
        'query': 'Pantera Minerals',
        'urls': [
            'https://wcsecure.weblink.com.au/clients/panteraminerals/v2/HeadlineJson.aspx?numberHdPerPage=100',
            'https://panterali.com/investors/#company-reports'
        ]
    },
    'PTPI': {
        'name': 'Petros Pharmaceuticals, Inc.',
        'query': 'Petros Pharmaceuticals',
        'urls': ['https://investors.petrospharma.com/press-releases']
    },
    'PTRN': {
        'name': 'Pattern Inc',
        'query': 'Pattern Inc',
        'urls': ['https://www.pattern.com/about/newsroom']
    },
    'PUODY': {
        'name': 'Promotora y Operadora de Infraestructura, S. A. B. de C. V.',
        'query': 'PINFRA Promotora y Operadora de Infraestructura',
        'urls': ['https://www.pinfra.com.mx/eventos-relevantes']
    },
    'PUK': {
        'name': 'Prudential plc',
        'query': 'Prudential plc',
        'urls': ['https://www.prudentialplc.com/en/newsroom/company-news/']
    },
    'PVCT': {
        'name': 'Provectus Biopharmaceuticals, Inc.',
        'query': 'Provectus Biopharmaceuticals',
        'urls': [
            'https://provectus.substack.com/feed',
            'https://www.provectusbio.com/news/'
        ]
    },
    'PVH': {
        'name': 'PVH Corp.',
        'query': 'PVH Corp',
        'urls': ['https://www.pvh.com/news?facets=content_type%3DPress%20Releases']
    },
    'PVLEF': {
        'name': 'Po Valley Energy Limited',
        'query': 'Po Valley Energy',
        'urls': ['https://povalley.com/announcements']
    },
    'PVL': {
        'name': 'Permianville Royalty Trust',
        'query': 'Permianville Royalty Trust',
        'urls': ['https://www.permianvilleroyaltytrust.com/investor-relations/news-releases']
    }
}

def read_valid_targets(excel_path="Scrapers.xlsx"):
    shared_strings = []
    with zipfile.ZipFile(excel_path, 'r') as z:
        if 'xl/sharedStrings.xml' in z.namelist():
            sst_tree = ET.fromstring(z.read('xl/sharedStrings.xml'))
            for si in sst_tree.findall('{http://schemas.openxmlformats.org/spreadsheetml/2006/main}si'):
                text = ''.join(t.text for t in si.findall('.//{http://schemas.openxmlformats.org/spreadsheetml/2006/main}t') if t.text)
                shared_strings.append(text)

        sheet_tree = ET.fromstring(z.read('xl/worksheets/sheet1.xml'))
        rows = []
        for row in sheet_tree.findall('.//{http://schemas.openxmlformats.org/spreadsheetml/2006/main}row'):
            row_vals = []
            for c in row.findall('{http://schemas.openxmlformats.org/spreadsheetml/2006/main}c'):
                t = c.get('t')
                v = c.find('{http://schemas.openxmlformats.org/spreadsheetml/2006/main}v')
                val = v.text if v is not None else ''
                if t == 's' and val.isdigit():
                    val = shared_strings[int(val)]
                row_vals.append(val.strip())
            if any(row_vals):
                rows.append(row_vals)

    valid_targets = []
    skipped_targets = []
    for r in rows[1:]:
        ticker = r[0] if len(r) > 0 else ''
        url = r[1] if len(r) > 1 else ''
        if url.startswith('http://') or url.startswith('https://'):
            valid_targets.append((ticker, url))
        else:
            skipped_targets.append((ticker, url))

    return valid_targets, skipped_targets

def build_scraper(ticker, target_url, template_code):
    cfg = TICKER_CONFIGS.get(ticker, {
        'name': f"{ticker} Corporation",
        'query': ticker,
        'urls': [target_url]
    })
    
    code = template_code
    
    # Replace BASE_URL
    code = re.sub(
        r'BASE_URL\s*=\s*"[^"]*"',
        f'BASE_URL = "{cfg["urls"][0]}"',
        code,
        count=1
    )
    # Replace COMPANY_NAME
    code = re.sub(
        r'COMPANY_NAME\s*=\s*"[^"]*"',
        f'COMPANY_NAME = "{cfg["name"]}"',
        code,
        count=1
    )
    # Replace TICKER
    code = re.sub(
        r'TICKER\s*=\s*"[^"]*"',
        f'TICKER = "{ticker}"',
        code,
        count=1
    )
    # Replace SEARCH_QUERY
    code = re.sub(
        r'SEARCH_QUERY\s*=\s*"[^"]*"',
        f'SEARCH_QUERY = "{cfg["query"]}"',
        code,
        count=1
    )
    
    # Replace urls in __init__
    urls_repr = repr(cfg["urls"])
    code = re.sub(
        r'self\.urls\s*=\s*urls\s*or\s*\[[^\]]*\]',
        f'self.urls = urls or {urls_repr}',
        code,
        count=1
    )
    
    out_file = f"{ticker}_scraper.py"
    with open(out_file, "w", encoding="utf-8") as f:
        f.write(code)
    print(f"Generated {out_file} for {ticker} ({cfg['name']})")
    return out_file

def run_single_scraper(ticker):
    mod_name = f"{ticker}_scraper"
    try:
        if mod_name in sys.modules:
            del sys.modules[mod_name]
        mod = importlib.import_module(mod_name)
        scraper = mod.CompanyNewsScraper()
        articles = scraper.scrape_headlines()
        with_date = sum(1 for a in articles if a.get('date'))
        with_time = sum(1 for a in articles if a.get('date') and not str(a['date']).endswith('00:00:00+00:00') and not str(a['date']).endswith('00:00:00'))
        sample_title = articles[0]['title'] if articles else "None"
        sample_date = articles[0].get('date', 'None') if articles else "None"
        return ticker, len(articles), with_date, with_time, sample_title, sample_date, None
    except Exception as e:
        return ticker, 0, 0, 0, "None", "None", str(e)

def main():
    print("=== READING TARGETS FROM SCRAPERS.XLSX ===")
    valid_targets, skipped_targets = read_valid_targets()
    print(f"Found {len(valid_targets)} valid targets:")
    for t, u in valid_targets:
        print(f"  [+] {t}: {u}")
    print(f"Skipping {len(skipped_targets)} targets without valid URLs:")
    for t, u in skipped_targets:
        print(f"  [-] {t}: {u}")

    with open("Reference_Scrapper.py", "r", encoding="utf-8") as f:
        template_code = f.read()

    print("\n=== GENERATING 13 SCRAPERS ===")
    for ticker, url in valid_targets:
        build_scraper(ticker, url, template_code)

    print("\n=== RUNNING ALL 13 SCRAPERS IN PARALLEL ===")
    results = {}
    with ThreadPoolExecutor(max_workers=5) as executor:
        futures = {executor.submit(run_single_scraper, t): t for t, _ in valid_targets}
        for fut in as_completed(futures):
            ticker, count, w_date, w_time, sample, sample_dt, err = fut.result()
            results[ticker] = (count, w_date, w_time, sample, sample_dt, err)
            status_str = f"COUNT: {count} | DATE_MATCH: {w_date}/{count} | TIME_MATCH: {w_time}" if not err else f"ERROR: {err}"
            print(f"[{ticker}] -> {status_str} | Date: {sample_dt} | Title: {sample[:45]}")

    print("\n=== FINAL VERIFIED DATE & TIME REPORT ===")
    total_articles = sum(c for c, _, _, _, _, _ in results.values())
    total_dated = sum(wd for _, wd, _, _, _, _ in results.values())
    total_timed = sum(wt for _, _, wt, _, _, _ in results.values())
    print(f"{'Ticker':8s} | {'Articles':8s} | {'Date Verified':14s} | {'Time Matched':13s} | {'Sample Timestamp':26s}")
    print("-" * 80)
    for t, _ in valid_targets:
        count, w_date, w_time, sample, sample_dt, err = results.get(t, (0, 0, 0, "None", "None", "Missing"))
        print(f"{t:8s} | {count:8d} | {w_date:4d}/{count:<4d} ({w_date/max(count,1)*100:5.1f}%) | {w_time:4d} articles | {str(sample_dt):26s}")
    print("-" * 80)
    print(f"TOTAL ARTICLES   : {total_articles}")
    print(f"TOTAL WITH DATES : {total_dated}/{total_articles} ({total_dated/max(total_articles,1)*100:.1f}%)")
    print(f"WITH EXACT TIME  : {total_timed} articles")

if __name__ == "__main__":
    main()
