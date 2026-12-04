| Metric | organizations | people |
|---|---:|---:|
| Decision accuracy | 98.4% | 94.1% |
| Match precision | 96.6% | 92.9% |
| Match recall | 100.0% | 92.9% |
| NEW-vs-existing accuracy | 98.4% | 94.1% |
| Link precision (all fields) | 91.8% | 95.0% |
| Link precision: domain | 95.0% (57/60) |  |
| Link precision: linkedin | 87.5% (49/56) | 89.3% (25/28) |
| Link precision: crunchbase | 91.1% (51/56) | 100.0% (21/21) |
| Link precision: x | 94.4% (34/36) | 100.0% (11/11) |
| Link coverage: domain | 79.2% |  |
| Link coverage: linkedin | 71.0% | 62.5% |
| Link coverage: crunchbase | 70.8% | 52.5% |
| Link coverage: x | 66.7% | 57.9% |
| Dedupe pairwise F1 | 100.0% (P 100.0%, R 100.0%) | 100.0% (P 100.0%, R 100.0%) |

| Trap | organizations | people |
|---|---:|---:|
| `match_exact` | 14/14 | 10/10 |
| `match_former_name` | 14/14 |  |
| `match_homonym` | 6/6 | 3/4 |
| `match_short_name` | 10/10 |  |
| `match_variant` | 12/12 | 13/14 |
| `new_duplicate` | 18/18 | 12/12 |
| `new_homonym` | 12/12 |  |
| `new_namesake` |  | 12/14 |
| `new_parent` | 6/6 |  |
| `new_plain` | 22/22 | 14/14 |
| `new_subsidiary` | 12/14 |  |

Run: online, model `openai/gpt-4.1`, 117.0 s, $0.8770 OpenRouter (321 LLM calls, 0 cached), 5 Serper queries (301 cached), 6 page fetches, 0 retries.
