# resolvr

![resolvr: entity resolution with an LLM and web search](docs/header.png)

**Entity resolution for organizations and people, with an LLM and web search.**

resolvr takes a batch of incoming records (a name and a bit of text), decides for each one whether it is
already in your database or new, links duplicate new records to each other, and finds the official website,
LinkedIn, Crunchbase and X pages for the new ones. Web search supplies the evidence, an LLM makes the
judgment calls, and plain rules keep it honest: it can only pick from candidates and URLs it actually saw,
every call is cached, and the run always finishes with a complete, valid output even when an API is down.
On a 196-record benchmark built from Wikidata it gets **96.4% of match-or-new decisions right** (offline name
rules: 70.9%) for **$0.13 in LLM calls and about 300 searches**.

![resolvr replaying the benchmark run from its cache](docs/demo.gif)

## Contents

- [How it works](#how-it-works)
- [Quickstart](#quickstart)
- [Benchmark results](#benchmark-results)
- [Cost and latency](#cost-and-latency)
- [Design decisions and trade-offs](#design-decisions-and-trade-offs)
- [Limitations](#limitations)
- [Roadmap](#roadmap)

## How it works

```mermaid
flowchart LR
    IN[/"incoming records<br/>name + text"/] --> EV["1 · Evidence<br/>one web search<br/>per record"]
    EV --> CA["2 · Candidates<br/>fuzzy name + TF-IDF<br/>+ link hits"]
    DB[("existing<br/>database")] --> CA
    CA --> MA{"3 · Match<br/>LLM: candidate<br/>or NEW"}
    MA -- "NEW" --> EN["4 · Enrich<br/>profile-site search<br/>+ homepage links"]
    EN --> DD["5 · Dedupe<br/>pairwise LLM<br/>+ union-find"]
    DD --> OUT[/"output CSV<br/>+ decisions log"/]
    MA -- "existing id" --> OUT
```

(Static version: [docs/pipeline.svg](docs/pipeline.svg). Module-level detail: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).)

![the five stages with the counts from the benchmark run](docs/pipeline.gif)

**1. Evidence.** One Google search per record (via Serper): the quoted name plus a few keywords from its
text. The results feed both the matcher and the link finder, so one search does double duty.

**2. Candidates.** A cheap, generous shortlist of up to ten database rows from three signals:
fuzzy name similarity (catches `OATLY AB` vs `Oatly`), TF-IDF over name and description (catches renames
whose names share nothing), and **link hits**: database rows whose own website, LinkedIn, Crunchbase or X
URL appeared in this record's search results. A link hit is how the former name *Wind Mobile Corp.* finds
*Freedom Mobile* in the database.

**3. Match.** The LLM sees the incoming record, the candidates, the link hits and the top search results,
and returns a candidate id or `NEW` with a confidence and a reason. An id it was not offered is rejected
and a match below 0.55 confidence becomes `NEW`. The prompts name the traps explicitly: a subsidiary, parent
or same-name company is a different organization; a namesake with a different profession or country is a
different person.

**4. Enrich (new records only).** One more search restricted to the three profile sites, plus a plain fetch
of the likely homepage to read the social links in its header or footer. The LLM picks at most one URL per
field, and a pick is kept only if it was actually seen, is in the field's canonical form, is at least 0.65
confident, and does not belong to a database record (for a new entity that is almost always a parent,
investor or namesake). Otherwise the field stays blank.

**5. Dedupe (new records only).** Pairs of new records with similar names or a shared link go to a pairwise
LLM check; union-find turns the verdicts into groups. Every member points `dup_of` at the group's first row
and the group shares one set of links.

**Service layer.** All three services (LLM, search, page fetch) sit behind small `Protocol` interfaces.
The real clients answer from a sqlite cache first, retry 429/5xx and network errors with exponential
backoff and jitter (honouring `Retry-After`), stop calling a service after repeated failures (circuit
breaker), stop starting calls after a time budget, and count spend from each response's own `usage` field.
A call that finally fails returns `None`, and every stage has a deterministic fallback for `None`.

## Quickstart

Requires Python 3.12+ and [uv](https://docs.astral.sh/uv/).

```bash
git clone <this repo> && cd resolvr
uv sync

# Replay the benchmark from the shipped cache: no keys, no network, about a second.
uv run resolvr match --db benchmark/data/db --input benchmark/data/input \
    --out out --cache benchmark/cache.sqlite --offline
uv run resolvr evaluate --gold benchmark/data/gold --pred out
```

To run on your own data, put one CSV per entity kind (`organizations.csv`, `people.csv`) in two folders:

```
db/organizations.csv      id,name,description,domain,linkedin,crunchbase,x
db/people.csv             id,name,description,linkedin,crunchbase,x
input/organizations.csv   id,name,text
input/people.csv          id,name,text
```

```bash
cp .env.example .env      # add OPENROUTER_API_KEY and SERPER_API_KEY
set -a; source .env; set +a
uv run resolvr match --db db --input input --out out
```

Output, per kind, in `--out`:

* `<kind>.csv`: `id, match_id, dup_of` and the link fields (filled only for `NEW` rows)
* `<kind>.decisions.jsonl`: decision, confidence, one-line reason, candidates and link hits per row
* `stats.json`: LLM calls, tokens, dollars, search queries, cache hits, retries, failures, run time

Useful options: `--model` (any OpenRouter model id, default `openai/gpt-4.1-mini`), `--offline` (cache and
rules only), `--limit N` (first N rows, for cheap trials), `--kinds people`, `--budget SECONDS`,
`--cache PATH` (default `.resolvr/cache.sqlite`).

```bash
uv run pytest        # offline tests with fake services
uv run ruff check .
```

## Benchmark results

The benchmark ([details](benchmark/README.md)) is built from Wikidata (CC0) by a reproducible script:
real organizations and people with known official links, split into an existing database and a noisy
incoming set with planted traps. Gold labels are derived from Wikidata ids, never hand-labelled.

Final run, `openai/gpt-4.1-mini`, 196 incoming records against 494 database rows:

| Metric | organizations (128) | people (68) |
|---|---:|---:|
| Decision accuracy (right id or right NEW) | **96.1%** | **97.1%** |
| Match precision | 91.8% | 93.3% |
| Match recall | 100.0% | 100.0% |
| NEW-vs-existing accuracy | 96.1% | 97.1% |
| Link precision, all fields | **87.6%** | **88.5%** |
| Link precision: domain | 87.9% (51/58) | |
| Link precision: LinkedIn | 87.0% (47/54) | 85.7% (24/28) |
| Link precision: Crunchbase | 90.6% (48/53) | 95.0% (19/20) |
| Link precision: X | 83.8% (31/37) | 84.6% (11/13) |
| Link coverage: domain / LinkedIn / Crunchbase / X | 70.8% / 68.1% / 66.7% / 60.8% | n/a / 60.0% / 47.5% / 57.9% |
| Dedupe pairwise F1 | 100.0% | 100.0% |

*Link precision* counts links filled on truly new rows whose Wikidata value is known; *coverage* is correct
links over all truly new rows that have a value. A blank is never counted as wrong, a wrong link always is.

Decisions per trap:

| Trap | organizations | people |
|---|---:|---:|
| exact name | 14/14 | 10/10 |
| casing / suffix / nickname / initial variant | 12/12 | 14/14 |
| short name or acronym | 10/10 | |
| former name | 14/14 | |
| same name twice in the DB, pick the right one | 6/6 | 4/4 |
| new, plain | 22/22 | 14/14 |
| new, mentioned twice | 18/18 | 12/12 |
| new subsidiary of a DB parent | **10/14** | |
| new parent of a DB subsidiary | 6/6 | |
| new, but a same-name entity is in the DB | 11/12 | **12/14** |

The weak spots are where you would expect: a subsidiary gets merged into its parent (4 of 14), and two
namesakes get merged when the database row's description is too thin to contradict the incoming one.

**Comparisons** (same benchmark; files in [benchmark/history/](benchmark/history/)):

| Configuration | Decision accuracy (orgs / people) | Link precision (orgs / people) | LLM cost |
|---|---:|---:|---:|
| Offline: name rules only, no links | 71.9% / 69.1% | n/a | $0 |
| `gpt-4.1-mini`, first prompts (tuning run 1) | 93.0% / 94.1% | 86.9% / 90.2% | $0.15 |
| `gpt-4.1-mini`, final prompts | **96.1% / 97.1%** | 87.6% / 88.5% | $0.13 |
| `gpt-4.1`, final prompts | 98.4% / 94.1% | 91.8% / 95.0% | $0.88 |

The prompts were adjusted twice after reading the errors of the first run on this same benchmark (one
change about subsidiaries and same-name companies, one asking the model to list agreeing and disagreeing
facts before deciding about a person). There is no separate held-out set yet, so treat the final numbers
as tuned; the first-run row is the untuned reference. The larger model is about 7 times the price, better
on organizations and links, and slightly worse on people.

## Cost and latency

| Run | Wall time | LLM calls | LLM cost | Serper queries | Page fetches |
|---|---:|---:|---:|---:|---:|
| Fully cold (tuning run 1) | 177 s | 307 | $0.153 | 286 | 109 |
| Final prompts, LLM cold, searches cached | 71 s | 316 | $0.130 | 0 | 0 |
| Cached replay (`--offline`) | 0.2 s plus start-up | 0 | $0 | 0 | 0 |

That is about 1.6 LLM calls and 1.5 searches per record, or about $0.66 in LLM calls per 1,000 records at
`gpt-4.1-mini` prices, plus search. Cost is read from OpenRouter's `usage.cost` on each response, not
estimated. All development runs for this README together used $1.41 of OpenRouter credit and 306 Serper
queries.

## Design decisions and trade-offs

* **Retrieval is generous, the LLM decides.** The shortlist favours recall (the right row was in it for
  all 84 matched records in the benchmark); precision comes from the LLM and the rules around it. Pure
  string similarity cannot know that *Micro Compact Car AG* became *smart*.
* **Search results as identity evidence.** Comparing result URLs with the links already stored in the
  database costs nothing beyond the search already made, is exact, and catches renames.
* **Closed choices only.** The model picks from ids and URLs we show it. It cannot invent a match or a
  link, so a hallucination degrades to "no answer" and a fallback, never to a confident wrong URL.
* **A blank beats a wrong link.** Links need confidence 0.65 or more and must not belong to an existing
  record. Coverage is around 60 to 70%; precision is around 88%.
* **One search per record, one more per new record.** Site-restricted searches for LinkedIn, Crunchbase
  and X are combined into one query with Google's `OR`. More searches would raise coverage and cost.
* **Deterministic and cacheable.** Temperature 0, JSON-object answers, and a cache keyed by the exact
  request. Re-running is free, a prompt change only re-spends the calls it touches, and the shipped cache
  reproduces the reported numbers byte for byte without keys.
* **Threads, not asyncio.** Every stage is a `ThreadPoolExecutor.map` over records, with per-service
  semaphores for rate limits. It is network-bound work and threads keep the code synchronous and easy to read.
* **Fallbacks everywhere.** No key, a dead service, or a blown time budget each fall back to name rules
  (unique exact name matches, everything else is NEW), exact-key dedupe, and blank links.

## Limitations

* The benchmark is small (196 records), built from Wikidata, and its descriptions are generated from
  structured facts. Real inputs (news text, forms, CRM exports) are messier. See
  [benchmark/README.md](benchmark/README.md) for label noise in Wikidata itself.
* Many benchmark entities are well known, so the model's own knowledge helps more than it would on
  long-tail companies.
* Prompts were tuned on the same benchmark they are scored on (see above).
* Subsidiaries and thinly described namesakes remain the main error source.
* Homepage fetches read static HTML only; sites that render links with JavaScript yield nothing.
* Everything is batch: the database is a CSV loaded in memory, and new records are not added to it
  during a run.
* Only OpenRouter and Serper clients exist today, though each is one small class behind an interface.

## Roadmap

- [ ] A second, held-out benchmark build (different seed) to measure the tuned prompts honestly
- [ ] Rules-first routing: decide exact link hits and unique exact names without the LLM, send only the
      ambiguous rest
- [ ] Escalate low-confidence decisions to a larger model instead of using it everywhere
- [ ] Embedding retrieval for large databases, replacing in-memory TF-IDF
- [ ] Insert NEW records into the index as they are decided, so streaming input dedupes against them
- [ ] A review queue export: low-confidence decisions with their evidence, one question per item
- [ ] Cache expiry for page fetches and searches

## License

MIT, see [LICENSE](LICENSE). The benchmark data is derived from Wikidata and is CC0.
