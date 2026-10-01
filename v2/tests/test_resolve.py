import pytest

import resolve_dataset as rd

PAPER = {"title": "T", "authors": [], "year": 2024, "doi": None, "text": ""}


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    monkeypatch.setattr(rd, "contact_info", lambda paper: {"authors": [], "note": "n", "other_contact_methods": []})
    monkeypatch.setattr(rd, "_check_url", lambda url: url)


def sources(monkeypatch, by_query):
    """Fake every search source: by_query maps query -> list of candidates."""
    monkeypatch.setattr(rd, "SEARCH_SOURCES", (lambda q: by_query.get(q, []),))


def cand(source, title, access="public"):
    return {"source": source, "title": title, "url": f"https://x/{title}", "access": access}


def test_exact_match_beats_shorter_partial_match(monkeypatch):
    # the original GLUE -> LexGLUE bug
    sources(monkeypatch, {"GLUE": [cand("github", "coastalcph/lex-glue"), cand("huggingface", "nyu-mll/glue")]})
    r = rd.resolve_dataset("GLUE", PAPER)
    assert (r["status"], r["source"]) == ("PUBLIC", "huggingface")


def test_not_found_when_nothing_plausible(monkeypatch):
    sources(monkeypatch, {"Foo": [cand("zenodo", "Completely unrelated geology record")]})
    r = rd.resolve_dataset("Foo", PAPER, quote="the quote")
    assert r["status"] == "NOT_FOUND" and r["quote"] == "the quote"


def test_restricted_when_only_restricted_source_matches(monkeypatch):
    sources(monkeypatch, {"ICSD": [cand("re3data", "ICSD", access="restricted")]})
    assert rd.resolve_dataset("ICSD", PAPER)["status"] == "RESTRICTED"


def test_falls_back_to_alias_then_acronym(monkeypatch):
    sources(monkeypatch, {"Inorganic Crystal Structure Database (ICSD)": [cand("re3data", "Inorganic Crystal Structure Database", "restricted")]})
    r = rd.resolve_dataset("icsd data", PAPER, aliases=["Inorganic Crystal Structure Database (ICSD)"])
    assert r["status"] == "RESTRICTED"
    assert r["matched_query"] == "Inorganic Crystal Structure Database (ICSD)"


def test_curated_source_outranks_github_at_equal_match(monkeypatch):
    sources(monkeypatch, {"ICSD": [cand("github", "someone/ICSD"), cand("re3data", "ICSD", "restricted")]})
    r = rd.resolve_dataset("ICSD", PAPER)
    assert r["source"] == "re3data"


def test_paper_url_hint_makes_public(monkeypatch):
    sources(monkeypatch, {})
    r = rd.resolve_dataset("Custom Set", PAPER, url="https://data.example.org/custom")
    assert (r["status"], r["source"]) == ("PUBLIC", "paper_url")


def test_restrictive_access_note_overrides_public_hit(monkeypatch):
    sources(monkeypatch, {})
    r = rd.resolve_dataset("Custom Set", PAPER, url="https://x.org/d", access_note="available upon request")
    assert r["status"] == "RESTRICTED"


def test_restrictive_note_with_no_url_is_restricted_not_not_found(monkeypatch):
    sources(monkeypatch, {})
    r = rd.resolve_dataset("Custom Set", PAPER, access_note="restricted, data use agreement required")
    assert r["status"] == "RESTRICTED" and r["url"] is None


def test_unreachable_paper_url_is_ignored(monkeypatch):
    sources(monkeypatch, {})
    monkeypatch.setattr(rd, "_check_url", lambda url: None)
    assert rd.resolve_dataset("Custom Set", PAPER, url="https://dead.example.org")["status"] == "NOT_FOUND"


@pytest.mark.parametrize(
    "name,expected",
    [
        ("NASA B0005 and B0006 battery datasets", "NASA battery dataset"),
        ("QM9", None),  # single token: nothing to simplify
        ("CIFAR-10 dataset", None),  # already lean; id-like token "CIFAR-10" is kept
        ("Open Quantum Materials Database (OQMD)", "Open Quantum Materials Database"),
    ],
)
def test_simplify(name, expected):
    assert rd._simplify(name) == expected


def test_over_specific_name_resolves_through_simplified_query(monkeypatch):
    sources(monkeypatch, {"NASA battery dataset": [cand("kaggle", "NASA Battery Dataset")]})
    r = rd.resolve_dataset("NASA B0005 and B0006 battery datasets", PAPER)
    assert r["status"] == "PUBLIC" and r["matched_query"] == "NASA battery dataset"


QUOTE = "Our VQNN model achieves an RMSE of 0.0346 on the NASA B0005 and B0006 battery datasets"


def test_expand_from_quote_rebuilds_a_fragment_name():
    assert rd._expand_from_quote("NASA B0005", QUOTE) == "NASA battery dataset"
    assert rd._expand_from_quote("NASA B0006", QUOTE) == "NASA battery dataset"
    assert rd._expand_from_quote("Unrelated", QUOTE) is None
    assert rd._expand_from_quote("NASA B0005", "") is None


def test_fragment_name_resolves_using_the_papers_quote(monkeypatch):
    # the real failure: the extractor split "NASA B0005 and B0006 battery datasets" into IDs
    sources(monkeypatch, {"NASA battery dataset": [cand("kaggle", "NASA Battery Dataset")]})
    r = rd.resolve_dataset("NASA B0005", PAPER, QUOTE)
    assert r["status"] == "PUBLIC" and r["matched_query"] == "NASA battery dataset"


def test_fee_regex_does_not_match_feedback():
    assert not rd.RESTRICTIVE_NOTE_RE.search("collected via user feedback")
    assert rd.RESTRICTIVE_NOTE_RE.search("access requires a fee")
