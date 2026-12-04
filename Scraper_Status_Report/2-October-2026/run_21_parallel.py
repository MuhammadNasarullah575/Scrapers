import os
import sys
import re
import time
import subprocess
from concurrent.futures import ThreadPoolExecutor, as_completed

WORKSPACE_DIR = os.path.dirname(os.path.abspath(__file__))
VENV_PYTHON = os.path.join(WORKSPACE_DIR, "venv", "Scripts", "python.exe")

TICKERS_21 = [
    'UUUFF', 'VATE', 'VCGMF', 'VCUFF', 'VFORF', 'VIOT', 'VLNT', 'VLTLF',
    'VNOM', 'VRNS', 'VSMR', 'VVOS', 'VYGVQ', 'VYYRF', 'WCC', 'WDLF',
    'WDGRF', 'WEGZY', 'WELX', 'YMDLF', 'ZVTK'
]

def extract_stats(stdout_text):
    count = 0
    m = re.search(r"Total scraped headlines:\s*(\d+)", stdout_text)
    if m: count = int(m.group(1))
    else:
        m2 = re.search(r"Total verified headlines scraped for [^:]+:\s*(\d+)", stdout_text)
        if m2: count = int(m2.group(1))
        else:
            headlines = re.findall(r"\[(\d+)\]\s*Headline:", stdout_text)
            if headlines: count = max(int(h) for h in headlines)

    date_matches = re.findall(r"Date\s*:\s*(.+)", stdout_text)
    valid_dates = sum(1 for d in date_matches if d.strip() and d.strip().lower() != "none")
    return count, valid_dates

def run_scraper(ticker):
    fn = f"{ticker}_scraper.py"
    path = os.path.join(WORKSPACE_DIR, fn)
    t0 = time.time()
    try:
        proc = subprocess.run(
            [VENV_PYTHON, path],
            cwd=WORKSPACE_DIR,
            capture_output=True,
            text=True,
            timeout=60,
            encoding="utf-8",
            errors="replace"
        )
        duration = round(time.time() - t0, 1)
        count, valid_dates = extract_stats(proc.stdout or "")
        status = "SUCCESS" if proc.returncode == 0 else "ERROR"
        err = ""
        if proc.returncode != 0:
            err_lines = [l.strip() for l in (proc.stderr or "").splitlines() if l.strip()]
            err = err_lines[-1] if err_lines else f"code {proc.returncode}"
        return {"ticker": ticker, "status": status, "count": count, "valid_dates": valid_dates, "duration": duration, "error": err}
    except subprocess.TimeoutExpired:
        duration = round(time.time() - t0, 1)
        return {"ticker": ticker, "status": "TIMEOUT", "count": 0, "valid_dates": 0, "duration": duration, "error": "Timeout 60s"}
    except Exception as e:
        duration = round(time.time() - t0, 1)
        return {"ticker": ticker, "status": "EXCEPTION", "count": 0, "valid_dates": 0, "duration": duration, "error": str(e)[:80]}

def main():
    print(f"=== PARALLEL TESTING 21 SCRAPERS (6 WORKERS) ===")
    results = []
    with ThreadPoolExecutor(max_workers=6) as ex:
        futs = {ex.submit(run_scraper, t): t for t in TICKERS_21}
        for f in as_completed(futs):
            r = f.result()
            results.append(r)
            sym = "[+]" if r["count"] > 0 else ("[-]" if r["status"] == "SUCCESS" else "[!]")
            print(f"[{len(results):02d}/21] {sym} {r['ticker']:<7} | {r['status']:<7} | Count: {r['count']:<3} | Dates: {r.get('valid_dates', 0):<3} | Time: {r['duration']:>4.1f}s {(' | ' + r['error']) if r['error'] else ''}")
            sys.stdout.flush()

    results.sort(key=lambda x: x["ticker"])
    print("\n" + "="*50)
    print("SUMMARY RESULTS FOR 21 SCRAPERS:")
    print("="*50)
    for r in results:
        print(f"{r['ticker']:<8} : {r['count']:<4} articles (Dates: {r.get('valid_dates', 0):<3}) ({r['status']}) - {r['duration']}s")
    total_data = sum(r['count'] for r in results)
    total_dates = sum(r.get('valid_dates', 0) for r in results)
    with_data = len([r for r in results if r['count'] > 0])
    print(f"\nTotal Articles Scraped: {total_data}")
    print(f"Total Valid Dates Extracted: {total_dates}")
    print(f"Scrapers with Data: {with_data} / 21")

if __name__ == "__main__":
    main()
