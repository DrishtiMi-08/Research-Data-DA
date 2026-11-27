import requests

r = requests.get("https://api.core.ac.uk/v3/search/works", params={"q": 'doi:"10.3390/app15179452"', "limit": 1}, timeout=60)
res = r.json()["results"][0]
ft = res.get("fullText") or ""
print("keys:", sorted(k for k in res.keys() if res.get(k)))
print("fullText chars:", len(ft), "| CALCE in fullText:", "CALCE" in ft, "| downloadUrl:", res.get("downloadUrl"))
print("sourceFulltextUrls:", res.get("sourceFulltextUrls"))
for doi in ["10.1109/UPEC65436.2025.11279729", "10.62411/jimat.v2i2.15055", "10.1007/s42979-024-03046-2"]:
    r = requests.get("https://api.core.ac.uk/v3/search/works", params={"q": f'doi:"{doi}"', "limit": 1}, timeout=60)
    hits = r.json().get("results", []) if r.status_code == 200 else []
    print(doi, "->", r.status_code, "hits:", len(hits), "| fullText chars:", len((hits[0].get("fullText") or "")) if hits else 0)
print("rate headers:", {k: v for k, v in r.headers.items() if "ratelimit" in k.lower()})
