import os
import glob
import time
import json
import importlib.util
from concurrent.futures import ThreadPoolExecutor, as_completed

# Exclude ExperimentTARA_scraper.py
all_files = sorted([f for f in glob.glob('*_scraper.py') if f != 'ExperimentTARA_scraper.py'])

def test_file(fname):
    ticker = fname.replace('_scraper.py', '')
    t0 = time.time()
    try:
        spec = importlib.util.spec_from_file_location(ticker, fname)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        scraper = mod.CompanyNewsScraper(max_articles=10)
        articles = scraper.scrape_headlines()
        elapsed = round(time.time() - t0, 1)
        count = len(articles) if articles else 0
        first_title = articles[0].get('title', '') if count > 0 else ''
        return {
            'ticker': ticker,
            'file': fname,
            'count': count,
            'status': 'SUCCESS' if count > 0 else '0_ARTICLES',
            'elapsed': elapsed,
            'title': first_title,
            'error': ''
        }
    except Exception as e:
        elapsed = round(time.time() - t0, 1)
        return {
            'ticker': ticker,
            'file': fname,
            'count': 0,
            'status': 'ERROR',
            'elapsed': elapsed,
            'title': '',
            'error': str(e)[:120]
        }

print(f"Auditing all {len(all_files)} scrapers in parallel (8 worker threads)...")
results = []
with ThreadPoolExecutor(max_workers=8) as executor:
    futures = {executor.submit(test_file, f): f for f in all_files}
    for fut in as_completed(futures):
        res = fut.result()
        results.append(res)
        tag = "[+]" if res['count'] > 0 else "[-]"
        print(f"{tag} {res['ticker']:<7}: {res['count']} articles ({res['elapsed']}s) [{res['status']}] {res['title'][:40]}")

with open('audit_results.json', 'w', encoding='utf-8') as f:
    json.dump(results, f, indent=2)

successes = [r for r in results if r['count'] > 0]
zeros = [r for r in results if r['count'] == 0]

print("\n" + "=" * 60)
print(f"AUDIT COMPLETED: {len(successes)} SUCCESSFUL, {len(zeros)} WITH ISSUES")
print("=" * 60)
