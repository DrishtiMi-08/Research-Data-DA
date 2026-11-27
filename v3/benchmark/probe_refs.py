import requests

w = requests.get("https://api.openalex.org/works/doi:10.3390/app15179452", params={"select": "referenced_works"}, timeout=30).json()
ids = [i.rsplit("/", 1)[-1] for i in w["referenced_works"][:50]]
for flt in ["openalex:" + "|".join(ids[:25]), "ids.openalex:" + "|".join(ids[:25])]:
    r = requests.get("https://api.openalex.org/works", params={"filter": flt, "per-page": 50, "select": "title"}, timeout=30)
    n = len(r.json().get("results", [])) if r.status_code == 200 else r.text[:120]
    print(flt.split(":")[0], r.status_code, n)
r = requests.get("https://api.core.ac.uk/v3/search/works", params={"q": 'doi:"10.3390/app15179452"', "limit": 1}, timeout=30)
print("CORE (no key):", r.status_code, r.text[:150])
