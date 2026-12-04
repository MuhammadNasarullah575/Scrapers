# run_all_scrapers_report.py
import os
import sys
import time
import subprocess
from concurrent.futures import ThreadPoolExecutor, as_completed

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

import glob

# Load all scrapers present in the current directory
SCRAPER_FILES = sorted(glob.glob("*_scraper.py"))
SCRAPERS = [(f.replace("_scraper.py", ""), f, f"{f.replace('_scraper.py', '')} Inc.") for f in SCRAPER_FILES]


PYTHON_EXE = r"H:\Limox LLC\Internship\Scrappers\Scraper_Status_Report\29-September-2026\venv\Scripts\python.exe"

def run_scraper(item):
    ticker, filename, company = item
    filepath = os.path.join(os.path.dirname(os.path.abspath(__file__)), filename)
    t0 = time.time()
    try:
        proc = subprocess.run(
            [PYTHON_EXE, filepath],
            capture_output=True,
            text=True,
            timeout=90,
            encoding="utf-8",
            errors="replace"
        )
        elapsed = round(time.time() - t0, 1)
        output = proc.stdout
        count = 0
        for line in output.splitlines():
            if "Total scraped headlines:" in line:
                try:
                    count = int(line.split(":")[-1].strip())
                except Exception:
                    pass
        return {
            "ticker": ticker,
            "company": company,
            "filename": filename,
            "count": count,
            "exit_code": proc.returncode,
            "elapsed": elapsed,
            "error": proc.stderr[-200:].strip() if proc.returncode != 0 else ""
        }
    except subprocess.TimeoutExpired:
        return {
            "ticker": ticker,
            "company": company,
            "filename": filename,
            "count": 0,
            "exit_code": -1,
            "elapsed": 90.0,
            "error": "Timeout"
        }
    except Exception as e:
        return {
            "ticker": ticker,
            "company": company,
            "filename": filename,
            "count": 0,
            "exit_code": 1,
            "elapsed": round(time.time() - t0, 1),
            "error": str(e)
        }

if __name__ == "__main__":
    print(f"Starting parallel execution of all {len(SCRAPERS)} scrapers with 8 workers...", flush=True)
    start_all = time.time()
    results = []
    with ThreadPoolExecutor(max_workers=8) as executor:
        futures = {executor.submit(run_scraper, s): s for s in SCRAPERS}
        for future in as_completed(futures):
            res = future.result()
            print(f"[{res['ticker']}] Scraped: {res['count']} articles | Time: {res['elapsed']}s | Code: {res['exit_code']}", flush=True)
            results.append(res)

    results.sort(key=lambda x: [s[0] for s in SCRAPERS].index(x["ticker"]))
    total_time = round(time.time() - start_all, 1)
    total_articles = sum(r["count"] for r in results)

    print("\n" + "="*80, flush=True)
    print(f"FINAL REPORT: ALL {len(SCRAPERS)} SCRAPERS (Total Time: {total_time}s, Total Articles: {total_articles})", flush=True)
    print("="*80, flush=True)
    print(f"{'Ticker':<8} | {'Articles':<10} | {'Status':<10} | {'Time (s)':<10} | {'Company Name'}", flush=True)
    print("-" * 80, flush=True)
    lines = []
    lines.append(f"{'Ticker':<8} | {'Articles':<10} | {'Status':<10} | {'Time (s)':<10} | {'Company Name'}")
    lines.append("-" * 80)
    for r in results:
        status = "SUCCESS" if r["exit_code"] == 0 else f"ERR ({r['exit_code']})"
        line = f"{r['ticker']:<8} | {r['count']:<10} | {status:<10} | {r['elapsed']:<10} | {r['company']}"
        print(line, flush=True)
        lines.append(line)
    print("="*80, flush=True)

    import json
    with open("scraper_report.json", "w", encoding="utf-8") as f:
        json.dump({
            "total_scrapers": len(SCRAPERS),
            "total_articles": total_articles,
            "total_time": total_time,
            "results": results
        }, f, indent=2)

