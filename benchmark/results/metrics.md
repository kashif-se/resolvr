| Metric | organizations | people |
|---|---:|---:|
| Decision accuracy | 96.1% | 97.1% |
| Match precision | 91.8% | 93.3% |
| Match recall | 100.0% | 100.0% |
| NEW-vs-existing accuracy | 96.1% | 97.1% |
| Link precision (all fields) | 87.6% | 88.5% |
| Link precision: domain | 87.9% (51/58) |  |
| Link precision: linkedin | 87.0% (47/54) | 85.7% (24/28) |
| Link precision: crunchbase | 90.6% (48/53) | 95.0% (19/20) |
| Link precision: x | 83.8% (31/37) | 84.6% (11/13) |
| Link coverage: domain | 70.8% |  |
| Link coverage: linkedin | 68.1% | 60.0% |
| Link coverage: crunchbase | 66.7% | 47.5% |
| Link coverage: x | 60.8% | 57.9% |
| Dedupe pairwise F1 | 100.0% (P 100.0%, R 100.0%) | 100.0% (P 100.0%, R 100.0%) |

| Trap | organizations | people |
|---|---:|---:|
| `match_exact` | 14/14 | 10/10 |
| `match_former_name` | 14/14 |  |
| `match_homonym` | 6/6 | 4/4 |
| `match_short_name` | 10/10 |  |
| `match_variant` | 12/12 | 14/14 |
| `new_duplicate` | 18/18 | 12/12 |
| `new_homonym` | 11/12 |  |
| `new_namesake` |  | 12/14 |
| `new_parent` | 6/6 |  |
| `new_plain` | 22/22 | 14/14 |
| `new_subsidiary` | 10/14 |  |

Run: online, model `openai/gpt-4.1-mini`, 71.4 s, $0.1302 OpenRouter (316 LLM calls, 0 cached), 0 Serper queries (301 cached), 0 page fetches, 0 retries.
