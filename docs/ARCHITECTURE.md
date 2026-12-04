# Architecture

resolvr is about 1,200 lines of Python in `src/resolvr/`, comments included. Each module has one job and
none is over 200 lines. This page maps the modules, follows one record through the pipeline, and lists the failure handling.

## Modules

```
src/resolvr/
  cli.py        `resolvr match` and `resolvr evaluate`: argument parsing, writing outputs and stats.json
  pipeline.py   resolve(): runs the five stages in order, each over all records in a thread pool
  match.py      stages 1-3: evidence search, candidate shortlist, LLM decision with rule fallback
  retrieve.py   candidate retrieval: fuzzy name (rapidfuzz), TF-IDF (scikit-learn), link hits
  enrich.py     stage 4: profile-site search, homepage social links, LLM pick with guards
  dedupe.py     stage 5: plausible pairs, pairwise LLM verdicts, union-find groups
  prompts.py    every prompt, each returning one small JSON object
  services.py   LLM / Search / Fetcher protocols and the OpenRouter, Serper and HTTP clients
  retry.py      post_json with backoff, Retry-After, circuit breaker, time budget; Usage counters
  cache.py      sqlite key-value cache keyed by a hash of the exact request
  records.py    Record, Database (indexes by id, name key and link), CSV input and output
  normalize.py  name keys and canonical URL forms per link field
  evaluate.py   metrics and the markdown report
```

Dependencies point one way: `cli -> pipeline -> match / enrich / dedupe -> retrieve, services, records ->
normalize`. Only `services.py` and `retry.py` know about HTTP.

## The service layer

```mermaid
flowchart LR
    stage["pipeline stage"] --> proto["LLM / Search / Fetcher<br/>(Protocol)"]
    proto --> client["OpenRouterLLM / SerperSearch / WebFetcher"]
    client -- "1 · lookup" --> cache[("sqlite cache")]
    client -- "2 · on miss, if online" --> post["post_json"]
    post --> guard{"Guard:<br/>budget left?<br/>breaker closed?"}
    guard -- yes --> api["HTTP API"]
    api -- "429 / 5xx / network error" --> post
    api -- "200" --> client
    guard -- no --> none["None"]
    post -- "gave up" --> none
    none --> fallback["stage fallback"]
```

* **Protocols.** The pipeline only depends on three one-method interfaces:
  `LLM.complete_json(system, user)`, `Search.search(query)` and `Fetcher.page(url)`. Tests pass in fakes;
  another provider is one class.
* **Cache first.** Each client hashes its exact request (model, prompts and `max_tokens` for the LLM; query
  for search; URL for fetches) and returns a stored answer if there is one. Only parsed responses are
  stored, never headers or keys. Failed page fetches are cached too, so a re-run sees identical evidence and
  its LLM calls hit the cache.
* **Offline mode.** `--offline`, or a missing key, turns the client into cache-only. A fully cached run is
  therefore reproducible without any key, which is how CI and the README GIF run.
* **Retries.** `post_json` retries 408/409/425/429/5xx and network errors up to five attempts with
  exponential backoff (1, 2, 4, 8 s, capped at 30 s), multiplied by a random 0.75 to 1.25 so parallel
  threads do not retry in lockstep. A `Retry-After` header replaces the computed delay. Other 4xx errors are
  not retried: the request itself is wrong, and the response text goes into the run's notes.
* **Circuit breaker.** After 12 consecutive failed calls to one service, the `Guard` refuses new calls to it
  for the rest of the run. The run continues on fallbacks instead of spending minutes on a dead API.
* **Time budget.** No new call starts after `--budget` seconds (default 600), and no backoff sleeps past it.
* **Rate limits.** Each client has a bounded semaphore (8 LLM, 5 search, 8 fetch in flight).
* **Spend.** `Usage` counts calls, cache hits, failures, retries, tokens and dollars. Dollars come from
  OpenRouter's `usage.cost` on each response; list price is only a fallback when that field is missing.

## One record, end to end

Take the incoming organization `Wind Mobile Corp.`, a former name of `Freedom Mobile`.

1. **Evidence** (`match.gather_evidence`). The query is the quoted name without its legal form plus the
   first keywords of the text that are not stop words: `"Wind Mobile" Telecommunications industry Toronto Canada`.
2. **Candidates** (`match.shortlist`). One search result is the URL stored for Freedom Mobile in the
   database, so its id becomes a link hit and is placed first in the shortlist, ahead of fuzzy-name and
   TF-IDF candidates.
3. **Match** (`match.decide`). The LLM receives the record, up to ten candidates with descriptions and
   links, the link hits and eight search results, and answers with the Freedom Mobile id and a confidence.
   The id is checked against the shortlist and the confidence against 0.55.
4. A record decided `NEW` would continue to **enrich** (`enrich.collect_options` then `enrich.enrich`):
   one `site:` search for the three profile sites, the evidence results, parent domains of subdomains
   (`careers.acme.com` adds `acme.com`), and social links from up to two fetched homepages. Options owned by
   a database record are dropped before the LLM sees them. The LLM's pick per field must be one of the
   options and at least 0.65 confident.
5. **Dedupe** (`dedupe.dedupe`) compares new records pairwise when their name keys are equal or close
   (rapidfuzz ratio of 90 or more), one name's words contain the other's, two people share a surname, or two
   records share a link. Confirmed pairs are merged with union-find; the earliest row of each group is the
   one the others point to with `dup_of`, and the group keeps the most confident link per field.

Every decision is written to `<kind>.decisions.jsonl` with its confidence, reason, candidates and link hits.

## Fallbacks

| Situation | What happens |
|---|---|
| Search fails or offline | No evidence and no link hits; candidates still come from name and TF-IDF |
| LLM fails, returns non-JSON twice, or names an id it was not offered | Rule: a unique exact name key matches; several exact names pick the one with a link hit or the best description match; otherwise NEW |
| Link LLM fails | All link fields blank |
| Dedupe LLM fails | Same group only when name keys are identical and no links contradict |
| A service keeps failing | Circuit breaker opens; the rest of the run uses the fallbacks above |
| Time budget reached | No new calls; cached answers and fallbacks finish the run |

The output always has one row per input row, every `match_id` is an existing id or `NEW`, and every
`dup_of` points at an input row. `tests/test_cli.py` checks this on the full benchmark with no network.

## Normalisation

`normalize.py` defines how two names or two links are compared:

* **Name keys.** ASCII-folded (`Ørsted` becomes `orsted`), punctuation removed, a leading `the` and trailing
  legal forms (`Inc`, `GmbH`, `AB`, `A/S`, `S.p.A.` ...) stripped for organizations; dots removed for people
  (`J.D. Smith` becomes `jd smith`).
* **Canonical links.** Each field has one form: `https://www.linkedin.com/company/<slug>` (or `/in/`),
  `https://www.crunchbase.com/organization/<slug>` (or `/person/`), `https://x.com/<handle>`, and a bare
  host for the domain. Country subdomains, tracking parameters, sub-pages and `twitter.com` all collapse to
  that form. Social and news hosts never count as a website.
* **Link identity.** `link_id` lowercases and strips scheme, `www.`, query and trailing slash. The database
  index, the "owned by a database record" guard and the evaluator all use it.

## Evaluation

`evaluate.py` reads the gold and output CSVs and reports decision accuracy, match precision and recall,
NEW-vs-existing accuracy, per-field link precision and coverage, dedupe pairwise precision, recall and F1,
accuracy per trap, and the run's cost and time from `stats.json`. Links are scored only on rows that are
truly new and were called new, and only where the gold value is known.
