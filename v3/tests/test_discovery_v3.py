import discover_papers as dp
import fulltext as ft


def paper(title, doi=None, oid=None, refs=(), found_by="search"):
    return {"title": title, "doi": doi, "authors": [], "year": 2025, "text": f"{title} abstract", "url": None,
            "venue": None, "openalex_id": oid, "_refs": list(refs), "found_by": found_by}


# ---------- helpers ----------

def test_dedupe_by_doi_title_and_openalex_id():
    papers = [paper("A", "10.1/a"), paper("a!", "10.1/A"), paper("B", oid="W1"), paper("B.", oid="W1"), paper(None), paper("C")]
    assert [p["title"] for p in dp._dedupe(papers)] == ["A", "B", "C"]


def test_keywords_and_keyword_queries():
    assert dp._keywords("A Novel Framework for Quantum Machine Learning in EV Battery Systems") == ["Quantum", "Machine", "Learning", "EV", "Battery"]
    qs = dp._keyword_queries("synthesizing hybrid quantum machine learning and hardware security for EV battery")
    assert qs == ["synthesizing hybrid quantum machine", "quantum machine learning hardware", "learning hardware security EV"]
    assert dp._keyword_queries("short topic") == []


def test_expand_queries_uses_llm_only_with_opt_in_then_falls_back(monkeypatch):
    import llm

    calls = []

    def fake_llm(prompt):
        calls.append(prompt)
        return 'Sure: ["quantum ML battery health", "x", "EV battery anomaly detection", "quantum ML battery health"]'

    monkeypatch.setenv("QUERY_EXPANSION", "llm")
    monkeypatch.setattr(llm, "generate_with_fallback", fake_llm)
    topic = "synthesizing hybrid quantum machine learning and hardware security for EV battery"

    # Privacy: without the user's opt-in the topic never reaches the LLM provider.
    assert dp.expand_queries(topic)[0] == "synthesizing hybrid quantum machine" and calls == []

    assert dp.expand_queries("my project", use_llm=True) == ["quantum ML battery health", "EV battery anomaly detection"]
    assert len(calls) == 1

    monkeypatch.setenv("QUERY_EXPANSION", "off")  # server-wide kill switch beats the opt-in
    assert dp.expand_queries("my project", use_llm=True) == [] and len(calls) == 1

    def boom(prompt):
        raise llm.AllProvidersUnavailableError("down")

    monkeypatch.setenv("QUERY_EXPANSION", "llm")
    monkeypatch.setattr(llm, "generate_with_fallback", boom)
    assert dp.expand_queries(topic, use_llm=True)[0] == "synthesizing hybrid quantum machine"

def test_lookup_paper_extracts_doi_from_urls(monkeypatch):
    seen = []

    class R:
        status_code = 200

        def json(self):
            return {"id": "https://openalex.org/W9", "title": "T", "doi": "https://doi.org/10.3390/app15179452",
                    "publication_year": 2025, "authorships": [], "primary_location": {}, "referenced_works": []}

    monkeypatch.setattr(dp, "get_with_retry", lambda url, **k: (seen.append(url), R())[1])
    p = dp.lookup_paper("see https://doi.org/10.3390/app15179452.")
    assert p["doi"] == "10.3390/app15179452" and p["openalex_id"] == "W9"
    assert seen[0].endswith("/works/doi:10.3390/app15179452")


def test_lookup_paper_title_requires_exact_or_prefix_match(monkeypatch):
    monkeypatch.setattr(dp, "_openalex_works", lambda params: [paper("Completely Different Paper About Fish")])
    assert dp.lookup_paper("Framework for Early Prediction of Lithium-Ion Battery Lifetime") is None
    monkeypatch.setattr(dp, "_openalex_works", lambda params: [paper("Framework for Early Prediction of Lithium-Ion Battery Lifetime: A Hybrid Quantum-Classical Approach")])
    assert dp.lookup_paper("Framework for Early Prediction of Lithium-Ion Battery Lifetime")["title"].startswith("Framework")


# ---------- orchestration (all network + embeddings faked) ----------

def fake_world(monkeypatch, search, refs_by_id, citing, scores):
    monkeypatch.setattr(dp, "_discover_s2", lambda q, n: None)
    monkeypatch.setattr(dp, "_discover_openalex", lambda q, n: [dict(p) for p in search.get(q, [])])
    monkeypatch.setattr(dp, "_openalex_by_ids", lambda ids: [dict(refs_by_id[i]) for i in ids if i in refs_by_id])
    monkeypatch.setattr(dp, "_openalex_citing", lambda oid, n: [dict(p) for p in citing.get(oid, [])])
    monkeypatch.setattr(dp, "lookup_paper", lambda ref: dict(refs_by_id[ref]) if ref in refs_by_id else None)
    monkeypatch.setattr(dp, "expand_queries", lambda topic, n=4, use_llm=False: [])
    import relevance

    monkeypatch.setattr(relevance, "score_papers", lambda topic, papers: [scores.get(p["title"], 0.1) for p in papers])


def test_pipeline_reranks_expands_and_filters(monkeypatch):
    topic = "quantum battery security"
    seed = paper("Quantum battery anomaly detection", oid="W1", refs=["W2"])
    noise = paper("Quantum dots in cosmetics", oid="W3")
    ref = paper("Battery health via VQNN (cited by seed)", oid="W2")
    citing = paper("Smart grid quantum review (cites seed)", oid="W4")
    fake_world(
        monkeypatch,
        search={topic: [noise, seed]},
        refs_by_id={"W2": ref},
        citing={"W1": [citing]},
        scores={seed["title"]: 0.9, ref["title"]: 0.8, citing["title"]: 0.6, noise["title"]: 0.1},
    )
    papers, steps = dp.discover_papers_with_queries(topic, limit=10)
    titles = [p["title"] for p in papers]
    assert titles == [seed["title"], ref["title"], citing["title"]]  # sorted by relevance, noise dropped
    assert papers[1]["found_by"].startswith("cited by:") and papers[2]["found_by"].startswith("cites:")
    assert all("_refs" not in p for p in papers)
    assert any(s.startswith("citation expansion") for s in steps)


def test_user_known_papers_are_kept_first_even_if_low_score(monkeypatch):
    topic = "quantum battery security"
    known = paper("Obscure journal paper", doi="10.62411/x", oid="W7")
    hit = paper("Quantum battery anomaly detection", oid="W1")
    fake_world(monkeypatch, search={topic: [hit]}, refs_by_id={"10.62411/x": known}, citing={}, scores={hit["title"]: 0.9, known["title"]: 0.05})
    papers, steps = dp.discover_papers_with_queries(topic, limit=10, known_papers=["10.62411/x", "10.1/missing"])
    assert [p["title"] for p in papers][:2] == [known["title"], hit["title"]]
    assert papers[0]["found_by"] == "added by user"
    assert any(s.startswith("known paper not found") for s in steps)


def test_no_expand_mode_is_plain_search(monkeypatch):
    fake_world(monkeypatch, search={"t": [paper("P1"), paper("P2")]}, refs_by_id={}, citing={}, scores={})
    papers, steps = dp.discover_papers_with_queries("t", limit=1, expand=False)
    assert [p["title"] for p in papers] == ["P1"] and steps == ["search: t"]


# ---------- uploaded PDFs ----------

def test_guess_pdf_metadata_finds_doi_and_title():
    text = ("Journal of Multiscale Materials Informatics\nVol. 02, No. 02, October 2025\n"
            "DOI: 10.62411/jimat.v2i2.15055\nISSN 3047-5724\n"
            "Framework for Early Prediction of Lithium-Ion Battery Lifetime: A Hybrid Quantum-Classical Approach\n"
            "Sheilla Rully Anggita, Muhamad Akrom\n")
    meta = ft.guess_pdf_metadata(text)
    assert meta["doi"] == "10.62411/jimat.v2i2.15055"
    assert meta["title"].startswith("Framework for Early Prediction")


def test_guess_pdf_metadata_joins_wrapped_titles_and_maps_arxiv_ids():
    text = ("arXiv:1812.05055v3 [cond-mat.mtrl-sci] 28 Feb 2019\n"
            "Graph Networks as a Universal Machine Learning\nFramework for Molecules and Crystals\n"
            "Chi Chen, Weike Ye, Yunxing Zuo, Chen Zheng, and Shyue Ping Ong\n"
            "Department of NanoEngineering, University of California San Diego\n")
    meta = ft.guess_pdf_metadata(text)
    assert meta["doi"] == "10.48550/arXiv.1812.05055"
    assert meta["title"] == "Graph Networks as a Universal Machine Learning Framework for Molecules and Crystals"


def test_read_pdf_file_rejects_non_pdf(tmp_path):
    p = tmp_path / "x.pdf"
    p.write_bytes(b"<html>nope</html>")
    assert ft.read_pdf_file(str(p)) == ""
