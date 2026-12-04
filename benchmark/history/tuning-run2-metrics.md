| Metric | organizations | people |
|---|---:|---:|
| Decision accuracy | 96.1% | 89.7% |
| Match precision | 91.8% | 81.8% |
| Match recall | 100.0% | 96.4% |
| NEW-vs-existing accuracy | 96.1% | 89.7% |
| Link precision (all fields) | 88.6% | 89.7% |
| Link precision: domain | 89.7% (52/58) |  |
| Link precision: linkedin | 88.9% (48/54) | 87.5% (21/24) |
| Link precision: crunchbase | 90.6% (48/53) | 95.2% (20/21) |
| Link precision: x | 83.8% (31/37) | 84.6% (11/13) |
| Link coverage: domain | 72.2% |  |
| Link coverage: linkedin | 69.6% | 52.5% |
| Link coverage: crunchbase | 66.7% | 50.0% |
| Link coverage: x | 60.8% | 57.9% |
| Dedupe pairwise F1 | 100.0% (P 100.0%, R 100.0%) | 90.9% (P 100.0%, R 83.3%) |

| Trap | organizations | people |
|---|---:|---:|
| `match_exact` | 14/14 | 10/10 |
| `match_former_name` | 14/14 |  |
| `match_homonym` | 6/6 | 4/4 |
| `match_short_name` | 10/10 |  |
| `match_variant` | 12/12 | 13/14 |
| `new_duplicate` | 18/18 | 11/12 |
| `new_homonym` | 11/12 |  |
| `new_namesake` |  | 9/14 |
| `new_parent` | 6/6 |  |
| `new_plain` | 22/22 | 14/14 |
| `new_subsidiary` | 10/14 |  |

Run: online, model `openai/gpt-4.1-mini`, 63.3 s, $0.1474 OpenRouter (267 LLM calls, 45 cached), 5 Serper queries (293 cached), 8 page fetches, 0 retries.
