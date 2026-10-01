"""Live resolution check against the real APIs (needs network + keys in .env).

    python check_resolution.py
"""

from resolve_dataset import resolve_dataset

PAPER = {"title": "t", "authors": [], "year": 2024, "doi": None, "text": ""}
CASES = [
    ("inorganic crystal structure database", ["Inorganic Crystal Structure Database (ICSD)"]),
    ("Open Quantum Materials Database (OQMD)", ["open quantum materials database", "OQMD"]),
    ("Materials Project", []),
    ("GLUE", []),
    ("QM9 data set", ["QM9"]),
    ("alloy phase diagram database", []),
]

for name, aliases in CASES:
    r = resolve_dataset(name, PAPER, "q", aliases=aliases)
    print(f"{r['status']:<10} {name[:40]:<42} src={r.get('source')} via={str(r.get('matched_query'))[:34]!r} {r.get('url')}")
