# The resolvr benchmark

A small, reproducible entity-resolution benchmark built from [Wikidata](https://www.wikidata.org). It is the
data behind every number in the main README.

| | organizations | people |
|---|---:|---:|
| Existing database rows | 296 | 198 |
| Incoming rows | 128 | 68 |
| Incoming rows that are in the database | 56 | 28 |
| Incoming rows that are new | 72 | 40 |
| Pairs of duplicate new rows | 9 | 6 |

## Provenance and licence

Every row is a real Wikidata item. Wikidata's structured data is released under
[CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/), so the CSVs here can be reused without
restriction. No text is copied from Wikipedia or any other site: descriptions are Wikidata's short English
descriptions plus sentences generated from structured facts (industry, country, headquarters, inception,
occupation, employer, birth year).

The link fields come straight from Wikidata properties:

| Field | Wikidata property | Stored as |
|---|---|---|
| `domain` | official website (P856) | bare host, `www.` removed |
| `linkedin` | LinkedIn company ID (P4264) / personal profile ID (P6634) | `https://www.linkedin.com/company/<id>` or `/in/<id>` |
| `crunchbase` | Crunchbase organization ID (P2088) / person ID (P2087) | `https://www.crunchbase.com/organization/<id>` or `/person/<id>` |
| `x` | X username (P2002) | `https://x.com/<name>` |

Numeric LinkedIn company ids are LinkedIn's internal ids, not the public page name, so they are treated as
unknown. When Wikidata lists several values (two official sites, two X accounts), all of them are accepted,
joined with `|` in the gold file.

The raw SPARQL responses used for this build are saved in `raw/` (gzipped JSON, about 0.6 MB).

## Files

```
data/db/<kind>.csv      the existing database: id, name, description, links
data/input/<kind>.csv   incoming records: id, name, text           (what the resolver sees)
data/gold/<kind>.csv    labels: id, match_id, dup_of, links, trap, wikidata QID
data/stats.json         row counts per trap
raw/*.json.gz           Wikidata snapshots the build reads
cache.sqlite            every search, page fetch and LLM answer of the reported run (no keys inside)
results/                output of that run: <kind>.csv, decisions, stats.json, metrics.md
history/                metrics of the earlier tuning runs, the offline baseline and a gpt-4.1 run
```

## How it is built

`build.py` makes a few SPARQL queries, then picks entities per trap with a deterministic, seeded order:

| Trap | What the incoming row looks like | Gold |
|---|---|---|
| `match_exact` | same name as the DB row | DB id |
| `match_variant` | casing, legal suffix, punctuation (`OATLY AB`, `The X`); for people a nickname, an initial or dropped middle names | DB id |
| `match_short_name` | Wikidata short name (P1813), e.g. an acronym | DB id |
| `match_former_name` | a former official name (P1448 with an end date) | DB id |
| `match_homonym` | the DB holds two items with this exact name; the row is one of them | DB id |
| `new_plain` | not in the DB | NEW |
| `new_duplicate` | not in the DB, mentioned twice with different wording | NEW, second row `dup_of` the first |
| `new_subsidiary` | the parent (P749) is in the DB, the subsidiary is not | NEW |
| `new_parent` | the subsidiary is in the DB, the parent is not | NEW |
| `new_homonym` / `new_namesake` | a different item with the exact same name is in the DB | NEW |

About 200 organizations and 150 people that never appear in the input are added to the database as
distractors. Each chosen entity must own its links outright (no link shared with another chosen entity), so
a link in the gold file identifies exactly one entity. Incoming rows need at least two known link fields
and at least one descriptive fact.

The build keeps its own small name helpers rather than importing resolvr, so changing the tool can never
change the benchmark it is measured on.

```bash
uv run python benchmark/build.py            # rebuild from raw/ (byte-identical output)
uv run python benchmark/build.py --refresh  # re-query Wikidata (results will drift as Wikidata changes)
```

## Known limitations

* **Labels are only as good as Wikidata.** Some links are stale, some are wrong (at least one database row
  carries a LinkedIn URL that points at a person's profile), and two Wikidata items can describe the same
  real person, which turns a correct "same person" call into a scored error. Nothing was hand-corrected.
* **Missing is not wrong.** When Wikidata has no value for a field, a link the tool finds there cannot be
  checked, so link precision is computed only over links whose gold value is known.
* **Generated text is plainer than real input.** Incoming descriptions are template sentences over a few
  facts, not messy prose from articles or forms.
* **Well-known entities are easier.** Many items are famous enough that the model already knows them.
* **Small.** 196 incoming rows; one or two decisions move a percentage by about a point.
