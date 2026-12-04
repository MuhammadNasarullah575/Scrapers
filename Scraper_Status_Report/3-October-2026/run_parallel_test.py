# run_parallel_test.py
import sys
import os
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor

SCRAPERS = [
    "XHG_scraper.py",
    "XNGSF_scraper.py",
    "XNGSY_scraper.py",
    "XPNGF_scraper.py",
    "XXI_scraper.py",
    "YALA_scraper.py",
    "YATRY_scraper.py",
    "YSHLF_scraper.py",
    "ZSPC_scraper.py",
    "ZTSTF_scraper.py",
    "ZSICY_scraper.py",
    "ZWS_scraper.py",
    "BIIB_scraper.py",
    "BRK_B_scraper.py",
    "COF_scraper.py",
    "COST_scraper.py",
    "DRI_scraper.py",
    "EIX_scraper.py",
    "IR_scraper.py",
    "SPG_scraper.py",
    "TDY_scraper.py",
    "VMC_scraper.py",
    "VZ_scraper.py",
    "WELL_scraper.py",
    "EPIPF_scraper.py",
    "KNAMF_scraper.py",
    "SBMFF_scraper.py",
    "TBCCF_scraper.py"
]

PYTHON_EXE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "venv", "Scripts", "python.exe")

def run_scraper(scraper_name):
    scraper_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), scraper_name)
    start_time = time.time()
    try:
        proc = subprocess.run(
            [PYTHON_EXE, scraper_path],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=180
        )
        elapsed = time.time() - start_time
        stdout = proc.stdout or ""
        stderr = proc.stderr or ""
        
        # Count headlines
        count = 0
        for line in stdout.split("\n"):
            if "Total scraped headlines:" in line:
                m = [int(s) for s in line.split() if s.isdigit()]
                if m:
                    count = m[0]
                    break
            elif "Headline:" in line:
                count += 1
                
        return {
            "scraper": scraper_name,
            "status": "SUCCESS" if proc.returncode == 0 else f"FAILED (code {proc.returncode})",
            "headlines_count": count,
            "elapsed_seconds": round(elapsed, 2),
            "error": stderr.strip() if proc.returncode != 0 else ""
        }
    except Exception as e:
        elapsed = time.time() - start_time
        return {
            "scraper": scraper_name,
            "status": "EXCEPTION",
            "headlines_count": 0,
            "elapsed_seconds": round(elapsed, 2),
            "error": str(e)
        }

if __name__ == "__main__":
    if sys.platform == "win32":
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

    print(f"Starting parallel execution of all {len(SCRAPERS)} active scrapers from updated Scrapers.xlsx...\n", flush=True)
    start_all = time.time()
    
    with ThreadPoolExecutor(max_workers=8) as executor:
        results = list(executor.map(run_scraper, SCRAPERS))
        
    total_time = round(time.time() - start_all, 2)
    print("\n" + "="*85, flush=True)
    print(f"{'SCRAPER':<22} | {'STATUS':<12} | {'HEADLINES':<10} | {'TIME (s)':<10} | {'NOTES'}", flush=True)
    print("="*85, flush=True)
    
    total_headlines = 0
    all_success = True
    for r in results:
        total_headlines += r['headlines_count']
        if "SUCCESS" not in r['status']:
            all_success = False
        notes = r['error'][:30] if r['error'] else "Clean run"
        print(f"{r['scraper']:<22} | {r['status']:<12} | {r['headlines_count']:<10} | {r['elapsed_seconds']:<10} | {notes}", flush=True)
        
    print("="*85, flush=True)
    print(f"Total Headlines Scraped: {total_headlines}", flush=True)
    print(f"Total Parallel Test Time: {total_time}s", flush=True)
    print(f"Overall Result: {'100% SUCCESS' if all_success else 'ISSUES FOUND'}", flush=True)
    print("="*85, flush=True)
