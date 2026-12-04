| Metric | organizations | people |
|---|---:|---:|
| Decision accuracy | 71.9% | 69.1% |
| Match precision | 72.7% | 58.3% |
| Match recall | 57.1% | 75.0% |
| NEW-vs-existing accuracy | 71.9% | 70.6% |
| Link precision (all fields) | n/a | n/a |
| Link precision: domain | n/a (0/0) |  |
| Link precision: linkedin | n/a (0/0) | n/a (0/0) |
| Link precision: crunchbase | n/a (0/0) | n/a (0/0) |
| Link precision: x | n/a (0/0) | n/a (0/0) |
| Link coverage: domain | 0.0% |  |
| Link coverage: linkedin | 0.0% | 0.0% |
| Link coverage: crunchbase | 0.0% | 0.0% |
| Link coverage: x | 0.0% | 0.0% |
| Dedupe pairwise F1 | 100.0% (P 100.0%, R 100.0%) | 50.0% (P 100.0%, R 33.3%) |

| Trap | organizations | people |
|---|---:|---:|
| `match_exact` | 14/14 | 10/10 |
| `match_former_name` | 0/14 |  |
| `match_homonym` | 6/6 | 3/4 |
| `match_short_name` | 0/10 |  |
| `match_variant` | 12/12 | 8/14 |
| `new_duplicate` | 18/18 | 12/12 |
| `new_homonym` | 0/12 |  |
| `new_namesake` |  | 0/14 |
| `new_parent` | 6/6 |  |
| `new_plain` | 22/22 | 14/14 |
| `new_subsidiary` | 14/14 |  |

Run: offline (cache only), model `openai/gpt-4.1-mini`, 0.1 s, $0.0000 OpenRouter (0 LLM calls, 0 cached), 0 Serper queries (0 cached), 0 page fetches, 0 retries.
