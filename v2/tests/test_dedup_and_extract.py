import pytest

import extract_datasets as ex
from dedup import collapse_mentions


def m(name, quote="q", url=None, note=None, novel=False):
    return {"name": name, "quote": quote, "is_novel": novel, "url": url, "access_note": note}


def names(merged):
    return sorted(x["name"] for x in merged)


def test_merges_acronym_and_full_name_and_keeps_url():
    merged = collapse_mentions([m("Open Quantum Materials Database (OQMD)"), m("OQMD", url="http://oqmd.org")])
    assert len(merged) == 1
    assert merged[0]["name"] == "Open Quantum Materials Database (OQMD)"
    assert merged[0]["aliases"] == ["OQMD"]
    assert merged[0]["url"] == "http://oqmd.org"


def test_merges_generic_suffix_variants():
    assert len(collapse_mentions([m("QM9"), m("QM9 data set"), m("the QM9 dataset")])) == 1


def test_does_not_merge_related_but_distinct_datasets():
    merged = collapse_mentions([m("Materials Project"), m("MP-crystals-2018.6.1 data set"), m("GLUE"), m("SuperGLUE")])
    assert len(merged) == 4


@pytest.mark.parametrize(
    "name,generic",
    [
        ("a dataset of 706 compounds", True),
        ("our data", True),
        ("the corpus", True),
        ("the Penn Treebank", False),
        ("QM9", False),
        ("open quantum materials database", False),
        ("", True),
    ],
)
def test_is_generic_name(name, generic):
    assert ex.is_generic_name(name) is generic


def _fake_llm(monkeypatch, replies):
    it = iter(replies)
    monkeypatch.setattr(ex, "generate_with_fallback", lambda prompt: next(it))


def test_extract_parses_fenced_json_and_drops_generic(monkeypatch):
    _fake_llm(monkeypatch, ['```json\n[{"name": "MNIST"}, {"name": "a dataset of 5 things"}]\n```'])
    assert [d["name"] for d in ex.extract_datasets("text")] == ["MNIST"]


def test_extract_empty_array_is_a_valid_answer(monkeypatch):
    _fake_llm(monkeypatch, ["[]"])
    assert ex.extract_datasets("text") == []


def test_extract_retries_then_succeeds(monkeypatch):
    _fake_llm(monkeypatch, ["sorry, no idea", '[{"name": "MNIST"}]'])
    assert [d["name"] for d in ex.extract_datasets("text")] == ["MNIST"]


def test_extract_raises_instead_of_returning_empty_on_garbage(monkeypatch):
    _fake_llm(monkeypatch, ["nope", "still nope"])
    with pytest.raises(ex.ExtractionParseError):
        ex.extract_datasets("text")
