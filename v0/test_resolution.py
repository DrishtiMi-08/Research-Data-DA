"""Run resolve_dataset() over real cases and eyeball quality.

    python v0/test_resolution.py
"""

import json

from resolve_dataset import resolve_dataset

BERT_QUOTE = (
    "It obtains new state-of-the-art results on eleven natural language "
    "processing tasks, including pushing the GLUE score to 80.5%, MultiNLI "
    "accuracy to 86.7%, SQuAD v1.1 question answering Test F1 to 93.2 and "
    "SQuAD v2.0 Test F1 to 83.1."
)

BERT_PAPER = {
    "title": "BERT: Pre-training of Deep Bidirectional Transformers for Language Understanding",
    "authors": ["Jacob Devlin", "Ming-Wei Chang", "Kenton Lee", "Kristina Toutanova"],
    "year": 2019,
    "doi": "10.18653/v1/N19-1423",  # real, Crossref-registered DOI
    "text": BERT_QUOTE,
}

# Deliberately no DOI: your capstone abstracts don't carry one, so this
# exercises the "no DOI -> skip Crossref gracefully" path plus a realistic
# NOT_FOUND case for a niche, non-benchmark dataset name.
NASA_PAPER = {
    "title": "Predictive Maintenance of EV Components via FBG Sensors and Quantum Classification",
    "authors": None,
    "year": 2024,
    "doi": None,
    "text": "",
}

CASES = [
    ("GLUE", BERT_PAPER, BERT_QUOTE),
    ("MultiNLI", BERT_PAPER, BERT_QUOTE),
    ("SQuAD v1.1", BERT_PAPER, BERT_QUOTE),
    ("SQuAD v2.0", BERT_PAPER, BERT_QUOTE),
    (
        "NASA Prognostics Center of Excellence Battery Dataset",
        NASA_PAPER,
        "quantum-enhanced predictive maintenance relies on battery degradation data",
    ),
]


def main():
    for name, paper_info, quote in CASES:
        print(f"\n{'=' * 80}\nquery: {name}\n{'=' * 80}")
        result = resolve_dataset(name, paper_info, quote)
        print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
