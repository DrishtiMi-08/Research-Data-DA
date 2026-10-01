import discover_papers as dp
import fulltext as ft


def paper(title, doi=None):
    return {"title": title, "doi": doi, "authors": [], "year": 2024, "text": "", "url": None, "venue": None}


def test_merge_round_robins_queries_and_dedupes_by_doi_and_title():
    results = [
        ("q1", [paper("A", "10.1/a"), paper("B", "10.1/b"), paper("C")]),
        ("q2", [paper("a", "10.1/A"), paper("D"), paper("B!")]),  # same DOI (case) / same title (punctuation)
    ]
    merged = dp._merge(results, 10)
    assert [p["title"] for p in merged] == ["A", "B", "D", "C"]
    assert merged[0]["found_by"] == "q1" and merged[2]["found_by"] == "q2"


def test_merge_respects_limit_and_skips_untitled():
    results = [("q", [paper(None), paper("X"), paper("Y"), paper("Z")])]
    assert [p["title"] for p in dp._merge(results, 2)] == ["X", "Y"]


def test_expand_queries_keeps_topic_first_and_filters_junk(monkeypatch):
    import llm

    monkeypatch.setattr(llm, "generate_with_fallback", lambda p: 'Sure: ["quantum ML battery health", "x", "EV battery anomaly detection", "quantum ML battery health"]')
    qs = dp.expand_queries("my project")
    assert qs == ["my project", "quantum ML battery health", "EV battery anomaly detection"]


def test_expand_queries_falls_back_to_topic_when_llm_fails(monkeypatch):
    import llm

    def boom(prompt):
        raise llm.AllProvidersUnavailableError("down")

    monkeypatch.setattr(llm, "generate_with_fallback", boom)
    assert dp.expand_queries("my project") == ["my project"]


ATOM = """<feed xmlns="http://www.w3.org/2005/Atom">
<entry><title>Quantum   Neural Networks for\n Battery Health</title>
<link title="pdf" href="http://arxiv.org/pdf/2401.00001v1"/></entry>
<entry><title>Quantum Neural Networks for Battery Health: A Survey</title>
<link title="pdf" href="http://arxiv.org/pdf/2401.00002v1"/></entry>
</feed>"""


class Resp:
    status_code = 200
    content = ATOM.encode()

    def raise_for_status(self):
        pass


def test_arxiv_match_requires_the_exact_title(monkeypatch):
    monkeypatch.setattr(ft, "get_with_retry", lambda *a, **k: Resp())
    monkeypatch.setattr(ft, "try_acquire", lambda s: True)
    assert ft.find_arxiv_pdf("Quantum Neural Networks for Battery Health") == "https://arxiv.org/pdf/2401.00001v1"
    assert ft.find_arxiv_pdf("Quantum Neural Networks for Battery Lifetime") is None
    assert ft.find_arxiv_pdf("short") is None  # too short to match safely
