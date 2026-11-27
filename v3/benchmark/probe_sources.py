"""One-off checks for slice 1: can we read MDPI's HTML full text, and does
OpenAlex give us references/citations for the known papers?"""

import re

import requests

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/124.0 Safari/537.36"}

# MDPI: landing page and /htm full-text page
for url in ["https://www.mdpi.com/2076-3417/15/17/9452", "https://www.mdpi.com/2076-3417/15/17/9452/htm"]:
    r = requests.get(url, headers=UA, timeout=30)
    text = re.sub(r"<[^>]+>", " ", r.text)
    print(f"{url}: HTTP {r.status_code}, {len(r.text)} bytes html, 'CALCE' in text: {'CALCE' in text}, 'Data Availability' in text: {'Data Availability' in text}")

# OpenAlex: work lookup + references + citations
w = requests.get("https://api.openalex.org/works/doi:10.3390/app15179452", timeout=30).json()
print("openalex work:", w.get("id"), "| refs:", len(w.get("referenced_works", [])), "| cited_by_count:", w.get("cited_by_count"), "| landing:", (w.get("primary_location") or {}).get("landing_page_url"))
refs = w.get("referenced_works", [])[:60]
if refs:
    r = requests.get("https://api.openalex.org/works", params={"filter": "openalex_id:" + "|".join(i.rsplit('/', 1)[-1] for i in refs[:50]), "per-page": 50, "select": "id,title,doi,publication_year"}, timeout=30).json()
    titles = [x["title"] for x in r.get("results", [])]
    print(f"fetched {len(titles)} references in one call; sample:", [t[:60] for t in titles[:3]])
    print("sibling SAML/CITS paper among refs:", any("Variational Quantum" in (t or "") or "Thermal Risk" in (t or "") for t in titles))
c = requests.get("https://api.openalex.org/works", params={"filter": f"cites:{w['id'].rsplit('/', 1)[-1]}", "per-page": 10, "select": "title,doi"}, timeout=30).json()
print("citing works:", [x["title"][:60] for x in c.get("results", [])])

# Is the JIMAT paper indexed anywhere?
for q in ["Framework for Early Prediction of Lithium-Ion Battery Lifetime: A Hybrid Quantum-Classical Approach"]:
    r = requests.get("https://api.openalex.org/works", params={"search": q, "per-page": 3, "select": "title,doi"}, timeout=30).json()
    print("JIMAT via OpenAlex search:", [x["title"][:70] for x in r.get("results", [])])
    r = requests.get("https://api.openalex.org/works/doi:10.62411/jimat.v2i2.15055", timeout=30)
    print("JIMAT via OpenAlex DOI:", r.status_code)
    r = requests.get("https://api.crossref.org/works/10.62411/jimat.v2i2.15055", timeout=30)
    print("JIMAT via Crossref DOI:", r.status_code, (r.json()["message"].get("title") if r.status_code == 200 else ""))
