"""Run a search the way the UI does and print the papers and datasets tabs.

    python search_check.py "project description" [papers]
"""

import os
import sys
import time

import requests
from dotenv import load_dotenv

load_dotenv()
BASE = os.environ.get("API_BASE", "http://localhost:8000")
H = {"X-API-Key": os.environ["API_KEY"]} if os.environ.get("API_KEY") else {}

topic = sys.argv[1]
limit = int(sys.argv[2]) if len(sys.argv) > 2 else 20
job = requests.post(f"{BASE}/search", json={"topic": topic, "limit": limit}, headers=H, timeout=10).json()
job_id = job["job_id"]
print("job", job_id)

start, last = time.time(), None
while True:
    p = requests.get(f"{BASE}/jobs/{job_id}/papers", headers=H, timeout=30).json()
    line = f"{p['status']} {p['papers_done']}/{p['papers_total']} failed={p['papers_failed']}"
    if line != last:
        print(f"  {int(time.time() - start):>4}s {line}")
        last = line
    if p["status"] in ("completed", "failed") or time.time() - start > 1500:
        break
    time.sleep(5)

print("\nsearched for:", p["queries"])
print("\n--- Research papers ---")
for i, x in enumerate(p["papers"], 1):
    found = "; ".join(x["datasets"]) if x["datasets"] else (x["error"] or "-")
    print(f"{i:>2}. [{x['year']}] {x['title'][:78]}\n      read={x['text_used']}  datasets={found}")

r = requests.get(f"{BASE}/jobs/{job_id}/results", headers=H, timeout=30).json()
print(f"\n--- Datasets ({len(r['datasets'])}) ---")
for d in r["datasets"]:
    print(f"{d['status']:<11}{d['name'][:55]:<57}{d['source'] or '-':<12}{d['url'] or ''}")
