import os
import sys
import re
import time
import json
import csv
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed
import subprocess

WORKSPACE_DIR = os.path.dirname(os.path.abspath(__file__))
VENV_PYTHON = os.path.join(WORKSPACE_DIR, "venv", "Scripts", "python.exe")
if not os.path.exists(VENV_PYTHON):
    VENV_PYTHON = sys.executable

MAX_WORKERS = 6
TIMEOUT_SECONDS = 150

def get_scraper_files():
    files = []
    for f in os.listdir(WORKSPACE_DIR):
        if f.endswith("_scraper.py") and f != "run_parallel_scrapers.py":
            files.append(f)
    files.sort()
    return files

def extract_headline_count(stdout_text):
    # Match: "Total scraped headlines: 12"
    m1 = re.search(r"Total scraped headlines:\s*(\d+)", stdout_text)
    if m1:
        return int(m1.group(1))
    
    # Match: "Total verified headlines scraped for ...: 12"
    m2 = re.search(r"Total verified headlines scraped for [^:]+:\s*(\d+)", stdout_text)
    if m2:
        return int(m2.group(1))
    
    # Match highest [N] Headline:
    headlines = re.findall(r"\[(\d+)\]\s*Headline:", stdout_text)
    if headlines:
        return max(int(h) for h in headlines)
    
    return 0

def run_single_scraper(script_name):
    script_path = os.path.join(WORKSPACE_DIR, script_name)
    ticker = script_name.replace("_scraper.py", "")
    start_time = time.time()
    
    cmd = [VENV_PYTHON, script_path]
    try:
        proc = subprocess.run(
            cmd,
            cwd=WORKSPACE_DIR,
            capture_output=True,
            text=True,
            timeout=TIMEOUT_SECONDS,
            encoding="utf-8",
            errors="replace"
        )
        duration = round(time.time() - start_time, 2)
        stdout = proc.stdout or ""
        stderr = proc.stderr or ""
        
        if proc.returncode == 0:
            count = extract_headline_count(stdout)
            return {
                "ticker": ticker,
                "file": script_name,
                "status": "SUCCESS",
                "count": count,
                "duration_seconds": duration,
                "error": ""
            }
        else:
            # Check if count was printed before error
            count = extract_headline_count(stdout)
            # Grab last lines of stderr for short summary
            err_lines = [l.strip() for l in stderr.strip().splitlines() if l.strip()]
            err_msg = err_lines[-1] if err_lines else f"Exit code {proc.returncode}"
            return {
                "ticker": ticker,
                "file": script_name,
                "status": "ERROR" if count == 0 else "PARTIAL_ERROR",
                "count": count,
                "duration_seconds": duration,
                "error": err_msg[:120]
            }
    except subprocess.TimeoutExpired:
        duration = round(time.time() - start_time, 2)
        return {
            "ticker": ticker,
            "file": script_name,
            "status": "TIMEOUT",
            "count": 0,
            "duration_seconds": duration,
            "error": f"Exceeded {TIMEOUT_SECONDS}s timeout"
        }
    except Exception as e:
        duration = round(time.time() - start_time, 2)
        return {
            "ticker": ticker,
            "file": script_name,
            "status": "EXCEPTION",
            "count": 0,
            "duration_seconds": duration,
            "error": str(e)[:120]
        }

def main():
    if sys.platform == "win32":
        try:
            if sys.stdout and hasattr(sys.stdout, "reconfigure"):
                sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

    scrapers = get_scraper_files()
    total = len(scrapers)
    print(f"============================================================")
    print(f"PARALLEL SCRAPER RUNNER")
    print(f"Found {total} scrapers to execute.")
    print(f"Concurrency: {MAX_WORKERS} workers | Timeout: {TIMEOUT_SECONDS}s per scraper")
    print(f"Started at: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"============================================================\n")
    
    results = []
    completed_count = 0
    total_headlines = 0
    
    json_path = os.path.join(WORKSPACE_DIR, "scraping_report.json")
    csv_path = os.path.join(WORKSPACE_DIR, "scraping_report.csv")
    
    start_total_time = time.time()
    
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        future_to_scraper = {executor.submit(run_single_scraper, s): s for s in scrapers}
        
        for future in as_completed(future_to_scraper):
            completed_count += 1
            res = future.result()
            results.append(res)
            total_headlines += res["count"]
            
            status_symbol = "[+]" if res["count"] > 0 else ("[-]" if res["status"] == "SUCCESS" else "[!]")
            print(f"[{completed_count:02d}/{total:02d}] {status_symbol} {res['ticker']:<8} | {res['status']:<13} | Count: {res['count']:<4} | Time: {res['duration_seconds']:>6.1f}s {(' | ' + res['error']) if res['error'] else ''}")
            sys.stdout.flush()
            
            # Incremental save so data is never lost
            try:
                with open(json_path, "w", encoding="utf-8") as jf:
                    json.dump(results, jf, indent=2)
            except Exception:
                pass

    total_time = round(time.time() - start_total_time, 2)
    
    # Sort results alphabetically by ticker
    results.sort(key=lambda x: x["ticker"])
    
    # Save final JSON
    with open(json_path, "w", encoding="utf-8") as jf:
        json.dump(results, jf, indent=2)
        
    # Save CSV
    with open(csv_path, "w", newline="", encoding="utf-8") as cf:
        writer = csv.DictWriter(cf, fieldnames=["ticker", "file", "status", "count", "duration_seconds", "error"])
        writer.writeheader()
        writer.writerows(results)

    success_with_data = [r for r in results if r["count"] > 0]
    success_zero_data = [r for r in results if r["status"] == "SUCCESS" and r["count"] == 0]
    errors_or_timeouts = [r for r in results if r["status"] not in ("SUCCESS", "PARTIAL_ERROR")]

    print("\n" + "=" * 60)
    print("FINAL SUMMARY REPORT")
    print("=" * 60)
    print(f"Total Scrapers Executed    : {total}")
    print(f"Scrapers with Articles (>0): {len(success_with_data)}")
    print(f"Scrapers with 0 Articles   : {len(success_zero_data)}")
    print(f"Scrapers with Errors/Timeout: {len(errors_or_timeouts)}")
    print(f"Total Headlines Collected  : {total_headlines}")
    print(f"Total Time Taken           : {total_time}s ({round(total_time/60, 2)} minutes)")
    print(f"Saved JSON Report to       : {json_path}")
    print(f"Saved CSV Report to        : {csv_path}")
    print("=" * 60)

if __name__ == "__main__":
    main()
