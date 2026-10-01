"""Show raw per-source candidates and scores for one query.

    python debug_sources.py "dataset name"
"""

import sys

import resolve_dataset as rd

query = sys.argv[1]
for search in rd.SEARCH_SOURCES:
    for c in rd._score(search(query), query):
        print(f"{search.__name__[8:]:<12} sim={c['similarity']:.2f} exact={c['exact']!s:<5} {c['access']:<10} {c['title'][:60]}")
