"""Live check of the permission gate and downloads against the running stack.
Run inside the api container (it needs DB access and DOWNLOAD_DIR):

    docker compose exec api python download_smoke.py

Downloads only datasets smaller than SMOKE_MAX_MB (default 50).
"""

import os
import time
from datetime import datetime, timezone
from pathlib import Path

import requests
from sqlalchemy import select

from db import SessionLocal
from models import Dataset
from tasks import run_download

BASE = "http://localhost:8000"
HEADERS = {"X-API-Key": os.environ["API_KEY"]} if os.environ.get("API_KEY") else {}
ROOT = Path(os.environ["DOWNLOAD_DIR"])
SMOKE_MAX = int(os.environ.get("SMOKE_MAX_MB", "50")) * 1024 * 1024

CANDIDATES = [  # (key, name, status, source, url)
    ("smoke-hf", "awesome-chatgpt-prompts", "PUBLIC", "huggingface", "https://huggingface.co/datasets/fka/awesome-chatgpt-prompts"),
    ("smoke-zenodo", "Glue and Glue Testing", "PUBLIC", "zenodo", "https://zenodo.org/records/1766868"),
    ("smoke-kaggle", "NASA Battery Dataset", "PUBLIC", "kaggle", "https://www.kaggle.com/datasets/patrickfleith/nasa-battery-dataset"),
    ("smoke-github", "some github repo", "PUBLIC", "github", "https://github.com/bnarms/NASA-Battery-Dataset"),
    ("smoke-restricted", "ICSD", "RESTRICTED", "re3data", "https://icsd.products.fiz-karlsruhe.de/"),
]


def check(label, ok, detail=""):
    print(f"[{'PASS' if ok else 'FAIL'}] {label} {detail}")
    if not ok:
        raise SystemExit(1)


def files_on_disk() -> int:
    return sum(1 for p in ROOT.rglob("*") if p.is_file())


def post(path, **body):
    return requests.post(BASE + path, json=body, headers=HEADERS, timeout=120)


def get(path):
    return requests.get(BASE + path, headers=HEADERS, timeout=30).json()


ids = {}
with SessionLocal() as session:
    for key, name, status, source, url in CANDIDATES:
        row = session.execute(select(Dataset).where(Dataset.canonical_key == key)).scalar()
        if row is None:
            row = Dataset(canonical_key=key, name=name, status=status, source=source, url=url,
                          aliases=[], resolved_at=datetime.now(timezone.utc))
            session.add(row)
            session.commit()
        ids[key] = row.id

before = files_on_disk()
previews = post("/downloads/preview", dataset_ids=list(ids.values())).json()["previews"]
by_key = {k: next(p for p in previews if p["dataset_id"] == i) for k, i in ids.items()}
for k, p in by_key.items():
    print(f"  preview {k:<16} " + (p.get("error") or f"{p['source']} {p['total_bytes']} bytes, {p['file_count']} files, license={p['license']}"))

check("preview transferred no data", files_on_disk() == before)
check("RESTRICTED datasets are not auto-downloadable", "error" in by_key["smoke-restricted"])
for key in ("smoke-kaggle", "smoke-github"):
    pv = by_key[key]
    if "error" in pv:
        continue
    info, about = pv["summary"], pv["about"]
    more = "+" if pv["size_is_lower_bound"] else ""
    types = [(t["ext"], t["files"]) for t in info["by_type"][:4]]
    print(f"  review {key}: {pv['file_count']}{more} files, data-like={info['data_file_count']}, types={types}")
    print(f"     about: owner={about['owner']} updated={about['updated']} stats={about['stats']} tags={about['tags'][:4]}")
    for note in pv["notes"]:
        print("     note:", note[:120])

targets = {
    k: p for k, p in by_key.items()
    if "error" not in p and p["total_bytes"] is not None and p["total_bytes"] <= SMOKE_MAX and not p["size_is_lower_bound"]
}
skipped = [k for k, p in by_key.items() if "error" not in p and k not in targets]
print(f"  will download: {sorted(targets)}; previewed only (too big for smoke test): {skipped}")

# --- gate: things that must NOT download ---
some = next(iter(targets.values()))
check("confirm without acknowledge_terms is rejected", post("/downloads/confirm", request_ids=[some["request_id"]]).status_code == 400)
check("nothing downloaded after rejected confirm", files_on_disk() == before)

run_download.apply(args=[some["request_id"]])  # a worker picking up an UNCONFIRMED request
st = get(f"/downloads/{some['request_id']}")
check("worker refuses an unconfirmed request", st["status"] == "previewed" and files_on_disk() == before, f"(status={st['status']})")

# --- cancel path ---
cancel_me = post("/downloads/preview", dataset_ids=[some["dataset_id"]]).json()["previews"][0]
check("cancel a preview", post(f"/downloads/{cancel_me['request_id']}/cancel").status_code == 200)
res = post("/downloads/confirm", request_ids=[cancel_me["request_id"]], acknowledge_terms=True).json()["results"][0]
check("cancelled request cannot be confirmed", "error" in res, f"({res.get('error')})")

# --- confirmed downloads ---
req_ids = [p["request_id"] for p in targets.values()]
res = post("/downloads/confirm", request_ids=req_ids, acknowledge_terms=True).json()["results"]
check("explicit confirm accepted", all(r.get("status") == "confirmed" for r in res))
again = post("/downloads/confirm", request_ids=req_ids[:1], acknowledge_terms=True).json()["results"][0]
check("second confirm of the same request is rejected", "error" in again)

deadline = time.time() + 600
while time.time() < deadline:
    states = {rid: get(f"/downloads/{rid}") for rid in req_ids}
    if all(s["status"] in ("completed", "failed") for s in states.values()):
        break
    time.sleep(2)

for rid, s in states.items():
    print(f"  {s['name']:<28} {s['status']:<10} {s['bytes_downloaded']} bytes  {s['path'] or s['error']}")
    check(f"download completed: {s['name']}", s["status"] == "completed" and Path(s["path"]).exists() and any(Path(s["path"]).rglob("*")))
