# v2: search by keywords, a Research papers tab, and better coverage

Built after using v2 in the browser. The intended flow is: **type project keywords → see the research papers found → see the datasets those papers used** (the datasets tab is unchanged from before). Code is in `v2/`.

## Why only one dataset showed up before

The earlier run searched only **6 papers** (a test setting, not a real search). Three were off-topic, and only one had readable full text, so the rest were judged on their abstracts, which rarely name datasets.

## What changed

| Change | Why |
|---|---|
| **Search from the UI.** Type a project description or keywords, choose 10/20/30/50 papers, press Search. (Opening an earlier job by ID is still available.) | The job ID was an internal detail; the user starts from keywords. |
| **Query expansion.** An LLM turns the description into up to 4 focused search queries; the user's own wording is always searched too. The queries are shown in the UI. | A long description searched as one string matches badly. |
| **Merged results.** Each query's results are interleaved (so every sub-topic gets its best hits) and de-duplicated by DOI and title. Up to 50 papers per search. | Coverage across sub-topics, no repeats. |
| **Research papers tab.** Every paper in relevance order with title (linked), authors, venue, year, expandable abstract, whether the **full text or only the abstract** was read, and the datasets named in it. Updates live while the search runs. | Shows where datasets come from, and why a paper produced none. |
| **arXiv fallback for full text.** When the publisher's PDF isn't available, look for an arXiv preprint with the *exact same title* (a similar title could be a different paper). | IEEE papers are often only readable through their preprint. |
| **Same-link datasets merged in the results.** Rows that resolve to the same URL are shown as one dataset, with the other names as aliases. | "NASA battery datasets" and "NASA B0005 and B0006 battery datasets" were shown twice. |
| **More patience with LLM quotas.** A paper waits and retries for a few minutes when every free LLM is at its limit, instead of failing. | Bigger searches hit the free tiers harder. |

## Real run (the capstone topic, 20 papers)

Topic: "synthesizing hybrid quantum machine learning and hardware security for EV battery".

- **20/20 papers read, 0 failed, ~2 minutes.**
- Queries used: the topic itself, "quantum machine learning battery management", "hardware security electric vehicles", "hybrid quantum-classical neural networks", "secure EV battery monitoring".
- **Full text for 6 of 20 papers**; the rest were abstract only.
- **Datasets: 3** after merging: NASA battery datasets (2 papers, Kaggle), CIFAR-10 (Kaggle), ImageNet.

## Limits (honest)

- **Relevance drifts on broad sub-queries.** "hybrid quantum-classical neural networks" pulled in papers on 6G networks and ground-state energies. Roughly 8 of the 20 papers were squarely on topic.
- **Most papers are still abstract-only** (14 of 20). Datasets named only inside those papers are missed. This is the biggest coverage gap.
- **ImageNet resolved to a GitHub repository** (`jiweibo/ImageNet`), which is code rather than the dataset (the official ImageNet requires registration). The download review step flags code-only repositories.
- **The new UI hasn't been checked in a browser by me.** The script passes a syntax check, every element it uses exists in the page, and the API returns every field it reads.
- **Tests:** 83 pass (5 new: query merging and de-duplication, query expansion with fallback, exact-title arXiv matching).
