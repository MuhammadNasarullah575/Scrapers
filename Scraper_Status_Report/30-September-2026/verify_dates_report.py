import importlib
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed

tickers = [
    'PTBRY', 'PTKFY', 'PTKN', 'PTMEY', 'PTMLF', 'PTPI',
    'PTRN', 'PUODY', 'PUK', 'PVCT', 'PVH', 'PVLEF', 'PVL'
]

def audit_ticker(ticker):
    mod_name = f"{ticker}_scraper"
    try:
        if mod_name in sys.modules:
            del sys.modules[mod_name]
        mod = importlib.import_module(mod_name)
        scraper = mod.CompanyNewsScraper()
        articles = scraper.scrape_headlines()
        
        total = len(articles)
        with_date = 0
        without_date = 0
        dates_list = []
        samples = []
        
        for art in articles:
            d = art.get('date')
            t = art.get('title')
            u = art.get('url')
            if d:
                with_date += 1
                dates_list.append(d)
                if len(samples) < 3:
                    samples.append((t, d, u))
            else:
                without_date += 1
                if len(samples) < 3:
                    samples.append((t, "None", u))
                    
        dates_list_sorted = sorted(dates_list)
        min_date = dates_list_sorted[0] if dates_list_sorted else "N/A"
        max_date = dates_list_sorted[-1] if dates_list_sorted else "N/A"
        
        return ticker, {
            'total': total,
            'with_date': with_date,
            'without_date': without_date,
            'pct_with_date': round((with_date / total * 100), 1) if total > 0 else 0,
            'min_date': min_date,
            'max_date': max_date,
            'samples': samples,
            'error': None
        }
    except Exception as e:
        return ticker, {
            'total': 0,
            'with_date': 0,
            'without_date': 0,
            'pct_with_date': 0,
            'min_date': 'ERROR',
            'max_date': 'ERROR',
            'error': str(e),
            'samples': []
        }

def main():
    results = {}
    with ThreadPoolExecutor(max_workers=5) as executor:
        futures = {executor.submit(audit_ticker, t): t for t in tickers}
        for fut in as_completed(futures):
            ticker, data = fut.result()
            results[ticker] = data

    print("\n" + "="*80)
    print("=== SCRAPED DATA: DATE & TIME VERIFICATION AUDIT REPORT ===")
    print("="*80)
    
    total_all = 0
    total_dated = 0
    
    for ticker in tickers:
        r = results.get(ticker, {})
        total_all += r.get('total', 0)
        total_dated += r.get('with_date', 0)
        print(f"\n[{ticker}]")
        print(f"  * Total Scraped Articles : {r.get('total')}")
        print(f"  * Articles with Valid Date: {r.get('with_date')} ({r.get('pct_with_date')}%)")
        print(f"  * Articles Missing Date   : {r.get('without_date')}")
        print(f"  * Earliest Date Detected  : {r.get('min_date')}")
        print(f"  * Latest Date Detected    : {r.get('max_date')}")
        print("  * Verified Date Samples:")
        for s in r.get('samples', []):
            print(f"      - Date : {s[1]}")
            print(f"        Title: {s[0][:75]}")
            print(f"        URL  : {s[2][:75]}")

    overall_pct = round((total_dated / total_all * 100), 1) if total_all > 0 else 0
    print("\n" + "="*80)
    print(f"OVERALL SUMMARY: {total_dated}/{total_all} Articles with Exact Publication Dates ({overall_pct}%)")
    print("="*80)

if __name__ == "__main__":
    main()
