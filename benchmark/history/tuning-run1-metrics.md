| Metric | organizations | people |
|---|---:|---:|
| Decision accuracy | 93.0% | 94.1% |
| Match precision | 86.2% | 90.0% |
| Match recall | 100.0% | 96.4% |
| NEW-vs-existing accuracy | 93.0% | 94.1% |
| Link precision (all fields) | 86.9% | 90.2% |
| Link precision: domain | 83.6% (46/55) |  |
| Link precision: linkedin | 88.2% (45/51) | 85.2% (23/27) |
| Link precision: crunchbase | 92.0% (46/50) | 100.0% (21/21) |
| Link precision: x | 82.9% (29/35) | 84.6% (11/13) |
| Link coverage: domain | 63.9% |  |
| Link coverage: linkedin | 65.2% | 57.5% |
| Link coverage: crunchbase | 63.9% | 52.5% |
| Link coverage: x | 56.9% | 57.9% |
| Dedupe pairwise F1 | 100.0% (P 100.0%, R 100.0%) | 100.0% (P 100.0%, R 100.0%) |

| Trap | organizations | people |
|---|---:|---:|
| `match_exact` | 14/14 | 10/10 |
| `match_former_name` | 14/14 |  |
| `match_homonym` | 6/6 | 4/4 |
| `match_short_name` | 10/10 |  |
| `match_variant` | 12/12 | 13/14 |
| `new_duplicate` | 18/18 | 12/12 |
| `new_homonym` | 8/12 |  |
| `new_namesake` |  | 11/14 |
| `new_parent` | 6/6 |  |
| `new_plain` | 22/22 | 14/14 |
| `new_subsidiary` | 9/14 |  |

Run: online, model `openai/gpt-4.1-mini`, 176.7 s, $0.1530 OpenRouter (307 LLM calls, 5 cached), 286 Serper queries (11 cached), 109 page fetches, 0 retries.
