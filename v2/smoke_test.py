"""End-to-end check against the running Docker stack: submit a job, stream
progress over SSE, print results.

    python smoke_test.py "topic" [limit]

Reads API_KEY from v1/.env (or the environment).
"""

import json
import os
import sys

import requests
from dotenv import load_dotenv

load_dotenv()
BASE = os.environ.get("API_BASE", "http://localhost:8000")
HEADERS = {"X-API-Key": os.environ["API_KEY"]} if os.environ.get("API_KEY") else {}

topic = sys.argv[1] if len(sys.argv) > 1 else "quantum machine learning EV battery"
limit = int(sys.argv[2]) if len(sys.argv) > 2 else 6

resp = requests.post(f"{BASE}/search", json={"topic": topic, "limit": limit}, headers=HEADERS, timeout=10)
resp.raise_for_status()
job_id = resp.json()["job_id"]
print(f"job {job_id} accepted ({resp.elapsed.total_seconds():.2f}s)")

with requests.get(f"{BASE}/jobs/{job_id}/events", headers=HEADERS, stream=True, timeout=900) as stream:
    for line in stream.iter_lines(decode_unicode=True):
        if line.startswith("data: "):
            s = json.loads(line[6:])
            print(f"  {s['status']:<11} {s['papers_done']}/{s['papers_total']} done, {s['papers_failed']} failed")

results = requests.get(f"{BASE}/jobs/{job_id}/results", headers=HEADERS, timeout=30).json()
print(f"\n{len(results['datasets'])} datasets\n")
for d in results["datasets"]:
    print(f"{d['status']:<11} {d['name'][:50]:<52} papers={len(d['papers'])} {d['url'] or '-'}")
    for p in d["papers"]:
        contact = p.get("contact")
        if contact:
            print(f"            contact leads: {len(contact['authors'])} authors, other={contact['other_contact_methods']}")
