"""Live check of slice 1 against the running stack: search with known papers,
then add a paper by DOI and upload a PDF to the same job.

    python benchmark/slice1_smoke.py
"""

import os
import sys
import time
from pathlib import Path

import requests
from dotenv import load_dotenv

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
load_dotenv()
BASE = os.environ.get("API_BASE", "http://localhost:8000")
H = {"X-API-Key": os.environ["API_KEY"]} if os.environ.get("API_KEY") else {}
TOPIC = "synthesizing hybrid quantum machine learning and hardware security for EV battery"


def wait(job_id: str, timeout: int = 1500) -> dict:
    start = time.time()
    last = None
    while time.time() - start < timeout:
        p = requests.get(f"{BASE}/jobs/{job_id}/papers", headers=H, timeout=30).json()
        line = f"{p['status']} {p['papers_done']}/{p['papers_total']} failed={p['papers_failed']}"
        if line != last:
            print(f"  {int(time.time() - start):>4}s {line}")
            last = line
        if p["status"] in ("completed", "failed"):
            return p
        time.sleep(5)
    raise SystemExit("timed out")


def show(p: dict) -> None:
    print("steps:", *p["queries"], sep="\n   ")
    for i, x in enumerate(p["papers"], 1):
        found = "; ".join(x["datasets"]) if x["datasets"] else (x["error"] or "-")
        rel = f"{x['relevance']:.2f}" if x.get("relevance") is not None else "  - "
        print(f"{i:>2}. {rel} [{x['year']}] {(x['title'] or '')[:70]}\n      by={x['found_by'][:40]:<40} read={x['text_used']}  datasets={found}")


job = requests.post(f"{BASE}/search", json={
    "topic": TOPIC, "limit": 12,
    "known_papers": ["10.62411/jimat.v2i2.15055", "https://doi.org/10.3390/app15179452"],
}, headers=H, timeout=10).json()
print("job", job["job_id"])
show(wait(job["job_id"]))

print("\n--- add a paper by DOI (UPEC 2025) ---")
r = requests.post(f"{BASE}/jobs/{job['job_id']}/papers", json={"reference": "10.1109/UPEC65436.2025.11279729"}, headers=H, timeout=60)
print(r.status_code, r.json())

print("\n--- upload a PDF (arXiv 1812.05055, MEGNet: names QM9 / Materials Project in full text) ---")
pdf = requests.get("https://arxiv.org/pdf/1812.05055", timeout=60, headers={"User-Agent": "research-data-da/1.0"}).content
r = requests.post(f"{BASE}/jobs/{job['job_id']}/uploads", files={"file": ("megnet.pdf", pdf, "application/pdf")}, headers=H, timeout=120)
print(r.status_code, r.json())
p = wait(job["job_id"])
print("\nafter additions:")
show(p)
res = requests.get(f"{BASE}/jobs/{job['job_id']}/results", headers=H, timeout=30).json()
print(f"\n--- Datasets ({len(res['datasets'])}) ---")
for d in res["datasets"]:
    print(f"{d['status']:<11}{d['name'][:50]:<52}{d['source'] or '-':<12}papers={len(d['papers'])}  {d['url'] or ''}")
