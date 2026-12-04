"""Build the resolvr benchmark from Wikidata (CC0).

    uv run python benchmark/build.py            # rebuild from the saved snapshots in benchmark/raw/
    uv run python benchmark/build.py --refresh  # re-query Wikidata first (results will drift over time)

Every entity is a real Wikidata item with an official website, LinkedIn, Crunchbase or X id recorded there.
We split items into an "existing database" and a noisy "incoming" set and plant the traps a real resolver
meets: renames, short names, casing/legal-suffix variants, nicknames, subsidiaries vs parents, same-name
different entities and duplicates inside the incoming set. Labels come from the Wikidata QIDs, so the gold
file is derived, never hand-labelled.

Raw SPARQL responses are saved under benchmark/raw/ so the build is reproducible offline: the same snapshot
and seed always produce byte-identical CSVs.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import json
import re
import time
from collections import defaultdict
from pathlib import Path
from urllib.parse import urlparse

import httpx
from unidecode import unidecode

HERE = Path(__file__).resolve().parent
RAW = HERE / "raw"
OUT = HERE / "data"
SEED = "resolvr-v1"
ENDPOINT = "https://query.wikidata.org/sparql"
UA = "resolvr-benchmark-build/0.1 (open-source entity resolution benchmark)"

# How many incoming rows of each trap type. Matches point at a DB row; NEW rows are not in the DB.
ORG_PLAN = {"match_exact": 14, "match_variant": 12, "match_short_name": 10, "match_former_name": 14,
            "match_homonym": 6, "new_plain": 22, "new_duplicate": 9, "new_subsidiary": 14, "new_parent": 6,
            "new_homonym": 12}
PEOPLE_PLAN = {"match_exact": 10, "match_variant": 14, "match_homonym": 4, "new_plain": 14,
               "new_duplicate": 6, "new_namesake": 14}
ORG_DISTRACTORS = 200
PEOPLE_DISTRACTORS = 150

NICKNAMES = {"william": "Bill", "robert": "Bob", "richard": "Rick", "james": "Jim", "michael": "Mike",
             "thomas": "Tom", "daniel": "Dan", "christopher": "Chris", "matthew": "Matt", "joseph": "Joe",
             "benjamin": "Ben", "alexander": "Alex", "jonathan": "Jon", "nicholas": "Nick", "samuel": "Sam",
             "andrew": "Andy", "steven": "Steve", "stephen": "Steve", "edward": "Ed", "elizabeth": "Liz",
             "katherine": "Kate", "jennifer": "Jen", "anthony": "Tony", "david": "Dave", "timothy": "Tim",
             "gregory": "Greg", "kenneth": "Ken", "ronald": "Ron", "donald": "Don", "charles": "Charlie",
             "peter": "Pete", "jeffrey": "Jeff", "patrick": "Pat", "frederick": "Fred", "zachary": "Zach"}


# The build keeps its own tiny name and domain helpers instead of importing resolvr, so changing the tool
# can never silently change the benchmark it is measured on.
LEGAL = {"inc", "ltd", "llc", "gmbh", "ag", "sa", "spa", "plc", "ab", "as", "bv", "nv", "corp", "co", "limited",
         "corporation", "company", "group", "holding", "holdings", "srl", "sas", "oy", "oyj", "asa", "se"}


def org_key(name: str) -> str:
    toks = re.sub(r"[^a-z0-9 ]+", " ", unidecode(name).lower().replace("/", "")).split()
    while len(toks) > 1 and toks[-1] in LEGAL:
        toks.pop()
    return " ".join(toks)


def person_key(name: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9 ]+", " ", unidecode(name).lower().replace(".", "")).split())


def canon_domain(url: str) -> str:
    try:
        h = (urlparse(url if "://" in url else "https://" + url).hostname or "").lower().removeprefix("www.")
    except ValueError:
        return ""
    return "" if "." not in h or h.endswith("archive.org") else h


# ------------------------------------------------------------------ Wikidata access with snapshots

def sparql(name: str, query: str, refresh: bool) -> list[dict]:
    """Run a query once and keep the response in benchmark/raw/<name>.json.gz, so rebuilds are offline."""
    path = RAW / f"{name}.json.gz"
    if path.exists() and not refresh:
        return json.loads(gzip.decompress(path.read_bytes()))
    for attempt in range(4):
        resp = httpx.post(ENDPOINT, data={"query": query}, timeout=180,
                          headers={"Accept": "application/sparql-results+json", "User-Agent": UA})
        if resp.status_code == 200:
            break
        time.sleep(5 * (attempt + 1))  # the public endpoint throttles bursts
    resp.raise_for_status()
    rows = [{k: v["value"] for k, v in b.items()} for b in resp.json()["results"]["bindings"]]
    RAW.mkdir(parents=True, exist_ok=True)
    # mtime=0 keeps the gzip bytes identical between runs.
    path.write_bytes(gzip.compress(json.dumps(rows, sort_keys=True).encode(), mtime=0))
    return rows


def qid(uri: str) -> str:
    return uri.rsplit("/", 1)[-1]


def shuffled(items, salt: str) -> list:
    """Deterministic shuffle: sort by a hash of seed + salt + item."""
    return sorted(items, key=lambda x: hashlib.sha256(f"{SEED}|{salt}|{x}".encode()).hexdigest())


def batched(items: list, n: int):
    for i in range(0, len(items), n):
        yield i // n, items[i:i + n]


def values(qids) -> str:
    return " ".join(f"wd:{q}" for q in qids)


# ------------------------------------------------------------------ queries

ORG_POOL = """SELECT ?item ?label WHERE {
  ?item wdt:P2088 ?cb ; wdt:P4264 ?li ; wdt:P856 ?web .
  ?item rdfs:label ?label FILTER(lang(?label) = "en") }"""
PEOPLE_POOL = """SELECT ?item ?label WHERE {
  ?item wdt:P6634 ?li ; wdt:P2087 ?cb .
  ?item rdfs:label ?label FILTER(lang(?label) = "en") }"""
# Former names: an official name (P1448) with an end date (P582).
FORMER_NAMES = """SELECT ?item ?old WHERE {
  ?item wdt:P2088 ?cb ; wdt:P4264 ?li ; p:P1448 ?st . ?st ps:P1448 ?old ; pq:P582 ?end . }"""
SHORT_NAMES = """SELECT ?item ?short WHERE {
  ?item wdt:P2088 ?cb ; wdt:P4264 ?li ; wdt:P1813 ?short . FILTER(lang(?short) = "en") }"""
PARENTS = """SELECT ?child ?parent WHERE {
  ?child wdt:P749 ?parent ; wdt:P2088 ?c1 ; wdt:P4264 ?l1 . ?parent wdt:P2088 ?c2 ; wdt:P4264 ?l2 . }"""


def same_label_query(labels: list[str], people: bool) -> str:
    vals = " ".join(json.dumps(x) + "@en" for x in labels)
    kind = "wdt:P31 wd:Q5 ; wdt:P6634 ?li" if people else "wdt:P4264 ?li ; wdt:P856 ?web"
    return f"SELECT ?item ?label WHERE {{ VALUES ?label {{ {vals} }} ?item rdfs:label ?label ; {kind} . }}"


def org_details_query(qids) -> str:
    return f"""SELECT ?item (MIN(?l) AS ?label) (MIN(?d) AS ?desc) (MIN(?inc) AS ?inception)
  (GROUP_CONCAT(DISTINCT ?web; separator="|") AS ?webs) (GROUP_CONCAT(DISTINCT ?li; separator="|") AS ?lis)
  (GROUP_CONCAT(DISTINCT ?cb; separator="|") AS ?cbs) (GROUP_CONCAT(DISTINCT ?x; separator="|") AS ?xs)
  (MIN(?cl) AS ?country) (MIN(?hl) AS ?hq) (MIN(?il) AS ?industry) WHERE {{
  VALUES ?item {{ {values(qids)} }}
  ?item rdfs:label ?l FILTER(lang(?l) = "en")
  OPTIONAL {{ ?item schema:description ?d FILTER(lang(?d) = "en") }}
  OPTIONAL {{ ?item wdt:P856 ?web }} OPTIONAL {{ ?item wdt:P4264 ?li }}
  OPTIONAL {{ ?item wdt:P2088 ?cb }} OPTIONAL {{ ?item wdt:P2002 ?x }}
  OPTIONAL {{ ?item wdt:P571 ?inc }}
  OPTIONAL {{ ?item wdt:P17 ?c . ?c rdfs:label ?cl FILTER(lang(?cl) = "en") }}
  OPTIONAL {{ ?item wdt:P159 ?h . ?h rdfs:label ?hl FILTER(lang(?hl) = "en") }}
  OPTIONAL {{ ?item wdt:P452 ?i . ?i rdfs:label ?il FILTER(lang(?il) = "en") }}
}} GROUP BY ?item"""


def people_details_query(qids) -> str:
    return f"""SELECT ?item (MIN(?l) AS ?label) (MIN(?d) AS ?desc) (MIN(?b) AS ?born)
  (GROUP_CONCAT(DISTINCT ?li; separator="|") AS ?lis) (GROUP_CONCAT(DISTINCT ?cb; separator="|") AS ?cbs)
  (GROUP_CONCAT(DISTINCT ?x; separator="|") AS ?xs) (MIN(?cl) AS ?country)
  (GROUP_CONCAT(DISTINCT ?ol; separator="|") AS ?occupations)
  (GROUP_CONCAT(DISTINCT ?el; separator="|") AS ?employers) WHERE {{
  VALUES ?item {{ {values(qids)} }}
  ?item rdfs:label ?l FILTER(lang(?l) = "en")
  OPTIONAL {{ ?item schema:description ?d FILTER(lang(?d) = "en") }}
  OPTIONAL {{ ?item wdt:P6634 ?li }} OPTIONAL {{ ?item wdt:P2087 ?cb }} OPTIONAL {{ ?item wdt:P2002 ?x }}
  OPTIONAL {{ ?item wdt:P569 ?b }}
  OPTIONAL {{ ?item wdt:P27 ?c . ?c rdfs:label ?cl FILTER(lang(?cl) = "en") }}
  OPTIONAL {{ ?item wdt:P106 ?o . ?o rdfs:label ?ol FILTER(lang(?ol) = "en") }}
  OPTIONAL {{ ?item wdt:P108 ?e . ?e rdfs:label ?el FILTER(lang(?el) = "en") }}
}} GROUP BY ?item"""


def details(kind: str, qids: list[str], refresh: bool) -> dict[str, dict]:
    make = org_details_query if kind == "org" else people_details_query
    out = {}
    for _, chunk in batched(sorted(qids), 120):
        query = make(chunk)
        # Named by the query's hash: a different selection must never reuse another selection's snapshot.
        name = f"{kind}_details_{hashlib.sha256(query.encode()).hexdigest()[:10]}"
        for row in sparql(name, query, refresh):
            row["qid"] = qid(row.pop("item"))
            out[row["qid"]] = row
    return out


# ------------------------------------------------------------------ links in the database's own format

def split(v: str) -> list[str]:
    return sorted(x for x in (v or "").split("|") if x)


def org_links(e: dict) -> dict[str, list[str]]:
    domains = sorted({d for d in (canon_domain(w) for w in split(e.get("webs", ""))) if d})
    return {"domain": domains,
            # A numeric id is LinkedIn's internal id, not the public page name: treat it as unknown.
            "linkedin": [f"https://www.linkedin.com/company/{v}" for v in split(e.get("lis", "")) if not v.isdigit()],
            "crunchbase": [f"https://www.crunchbase.com/organization/{v}" for v in split(e.get("cbs", ""))],
            "x": [f"https://x.com/{v}" for v in split(e.get("xs", ""))]}


def person_links(e: dict) -> dict[str, list[str]]:
    return {"linkedin": [f"https://www.linkedin.com/in/{v}" for v in split(e.get("lis", ""))],
            "crunchbase": [f"https://www.crunchbase.com/person/{v}" for v in split(e.get("cbs", ""))],
            "x": [f"https://x.com/{v}" for v in split(e.get("xs", ""))]}


# ------------------------------------------------------------------ text: DB and incoming use different facts

def upper_first(s: str) -> str:
    return s[:1].upper() + s[1:]


def a_or_an(word: str) -> str:
    return "an" if word[:1].lower() in "aeiou" else "a"


def year(v: str) -> str:
    m = re.match(r"-?(\d{4})", v or "")
    return m.group(1) if m else ""


def org_db_text(e: dict) -> str:
    parts = [upper_first(e.get("desc", "").rstrip("."))]
    if year(e.get("inception", "")):
        parts.append(f"Founded {year(e['inception'])}")
    if e.get("hq"):
        parts.append(f"Headquarters: {e['hq']}")
    return ". ".join(p for p in parts if p) + "."


def org_incoming_text(e: dict, variant: int = 0) -> str:
    """An incoming description built from structured facts, not the DB's text, so retrieval has to work."""
    industry = e.get("industry", "")
    where = ", ".join(x for x in (e.get("hq"), e.get("country")) if x)
    y = year(e.get("inception", ""))
    if variant == 0:
        s = upper_first(f"{industry} organization" if industry else "organization")
        s += f" based in {where}" if where else ""
        s += f", founded in {y}." if y else "."
    else:  # the second mention of a duplicate reads differently
        s = (f"Operates in {industry}" if industry else "Operates") \
            + (f" out of {e.get('country') or where}" if where else "") + "."
        s += f" Established {y}." if y else ""
    return s


def person_incoming_text(e: dict, variant: int = 0) -> str:
    occ = split(e.get("occupations", ""))[:2]
    emp = [x.rstrip(".") for x in split(e.get("employers", ""))[:1]]
    country = e.get("country", "")
    y = year(e.get("born", ""))
    role = " and ".join(occ) or "professional"
    if variant == 0:
        s = f"Profile of {a_or_an(role)} {role}" + (f" from {country}" if country else "")
        s += f", associated with {emp[0]}." if emp else "."
        s += f" Born {y}." if y else ""
    else:
        s = (f"{country} " if country else "") + f"{role}" + (f" (born {y})" if y else "") + "."
        s += f" Previously at {emp[0]}." if emp else ""
    return upper_first(s)


def person_db_text(e: dict) -> str:
    d = e.get("desc", "").rstrip(".")
    return (d[0].upper() + d[1:] + ".") if d else "Professional profile."


# ------------------------------------------------------------------ name noise

def org_variant(name: str, n: int) -> str:
    """Casing / legal-suffix / punctuation variant that still names the same organization."""
    options = [name.upper(), name.lower(), f"{name} Inc.", f"{name}, Ltd", name.replace(" ", "-"),
               f"The {name}" if not name.lower().startswith("the ") else name[4:]]
    return options[n % len(options)]


def person_variant(name: str, n: int) -> str:
    toks = name.replace(",", "").split()
    toks = [t for t in toks if t.lower().strip(".") not in {"jr", "sr", "ii", "iii", "iv"}] or toks
    first = toks[0].lower()
    if first in NICKNAMES:
        return " ".join([NICKNAMES[first], *toks[1:]])
    if len(toks) > 2:
        return f"{toks[0]} {toks[-1]}"  # middle names dropped
    if n % 3 == 0:
        return name.upper()
    if n % 3 == 1:
        return f"{toks[0][0]}. {' '.join(toks[1:])}"  # initial
    return name.lower()


# ------------------------------------------------------------------ selection

def described(e: dict | None) -> bool:
    return bool(e and e.get("desc") and not re.fullmatch(r"Q\d+", e.get("label", "")))


def has_facts(e: dict | None) -> bool:
    """An incoming row needs something to resolve on beyond the name."""
    return bool(e) and any(e.get(k) for k in ("industry", "hq", "country", "occupations", "employers"))


def usable(e: dict | None, links: dict[str, list[str]]) -> bool:
    """Described, with facts, and at least two link fields known so link accuracy can be scored."""
    return described(e) and has_facts(e) and sum(bool(v) for v in links.values()) >= 2


def build_orgs(refresh: bool) -> tuple[list[dict], list[dict], list[dict]]:
    pool = defaultdict(set)  # label -> qids
    for r in sparql("org_pool", ORG_POOL, refresh):
        pool[r["label"]].add(qid(r["item"]))
    label_of = {q: lab for lab, qs in pool.items() for q in qs}

    former = defaultdict(list)
    for r in sparql("org_former_names", FORMER_NAMES, refresh):
        q = qid(r["item"])
        if q in label_of and org_key(r["old"]) != org_key(label_of[q]) \
                and org_key(r["old"]) not in org_key(label_of[q]) and org_key(label_of[q]) not in org_key(r["old"]):
            former[q].append(r["old"])
    short = defaultdict(list)
    for r in sparql("org_short_names", SHORT_NAMES, refresh):
        q = qid(r["item"])
        if q in label_of and org_key(r["short"]) != org_key(label_of[q]) and len(r["short"]) >= 3:
            short[q].append(r["short"])
    parent_pairs = [(qid(r["child"]), qid(r["parent"])) for r in sparql("org_parents", PARENTS, refresh)]
    parent_pairs = [(c, p) for c, p in parent_pairs if c in label_of and p in label_of and c != p]

    # Same-name organizations: another item with the same English label (any org with LinkedIn + website).
    labels = shuffled(pool, "org-labels")[:3000]
    same = defaultdict(set)
    for i, chunk in batched(sorted(labels), 300):
        for r in sparql(f"org_same_label_{i:02d}", same_label_query(chunk, people=False), refresh):
            same[r["label"]].add(qid(r["item"]))
    for lab, qs in pool.items():
        same[lab] |= qs
    homonym_groups = [sorted(qs) for lab, qs in sorted(same.items()) if len(qs) == 2]

    # Fetch details for everything we might use, then pick per trap.
    want = set(shuffled(former, "former")[:80]) | set(shuffled(short, "short")[:60])
    for c, p in shuffled(parent_pairs, "parents")[:90]:
        want |= {c, p}
    for g in shuffled(homonym_groups, "homonyms")[:60]:
        want |= set(g)
    plain = shuffled(label_of, "plain")[:700]
    want |= set(plain)
    info = details("org", sorted(want), refresh)
    links = {q: org_links(e) for q, e in info.items()}

    used: set[str] = set()
    owners: dict[str, str] = {}  # every link may belong to one chosen entity only, so gold is unambiguous
    db, incoming = [], []

    def take(*qs: str, db_only: tuple[str, ...] = ()) -> bool:
        """Claim entities: all or none, each owning links nobody else has. Entities that only sit in the DB
        (db_only) need a description but no links; the rest need enough links to score link accuracy."""
        mine = [v for q in qs if q in links for vs in links[q].values() for v in vs]
        if any(q in used or not described(info.get(q)) for q in qs) \
                or any(not usable(info.get(q), links.get(q, {})) for q in qs if q not in db_only) \
                or len(mine) != len(set(mine)) or any(v in owners for v in mine):
            return False
        used.update(qs)
        owners.update({v: "taken" for v in mine})
        return True

    def add_db(q: str) -> None:
        db.append({"qid": q, "name": info[q]["label"], "description": org_db_text(info[q]),
                   **{f: (v[0] if v else "") for f, v in links[q].items()}})

    def add_in(q: str, name: str, trap: str, matched: bool, variant: int = 0) -> None:
        incoming.append({"qid": q, "name": name, "text": org_incoming_text(info[q], variant), "trap": trap,
                         "matched": matched, "links": links[q]})

    def quota(trap: str) -> int:
        return ORG_PLAN[trap] - sum(r["trap"] == trap for r in incoming) // (2 if trap == "new_duplicate" else 1)

    for q in shuffled(former, "former-pick"):
        if quota("match_former_name") and q in info and take(q):
            add_db(q)
            add_in(q, shuffled(former[q], q)[0], "match_former_name", True)
    for q in shuffled(short, "short-pick"):
        if quota("match_short_name") and q in info and take(q):
            add_db(q)
            add_in(q, shuffled(short[q], q)[0], "match_short_name", True)
    for c, p in shuffled(parent_pairs, "parents"):
        if c in info and p in info:
            if quota("new_subsidiary") and take(c, p):
                add_db(p)
                add_in(c, info[c]["label"], "new_subsidiary", False)
            elif quota("new_parent") and take(c, p):
                add_db(c)
                add_in(p, info[p]["label"], "new_parent", False)
    for g in shuffled(homonym_groups, "homonyms"):
        a, b = g
        if a in info and b in info:
            if not usable(info[b], links[b]):
                a, b = b, a  # the incoming one is the one whose links we can score
            if quota("new_homonym") and take(a, b, db_only=(a,)):
                add_db(a)
                add_in(b, info[b]["label"], "new_homonym", False)
            elif quota("match_homonym") and has_facts(info[b]) and take(a, b, db_only=(a, b)):
                add_db(a)
                add_db(b)
                add_in(b, info[b]["label"], "match_homonym", True)
    n = 0
    for q in plain:
        if q not in info:
            continue
        if quota("match_exact") and take(q):
            add_db(q)
            add_in(q, info[q]["label"], "match_exact", True)
        elif quota("match_variant") and take(q):
            add_db(q)
            add_in(q, org_variant(info[q]["label"], n), "match_variant", True)
            n += 1
        elif quota("new_plain") and take(q):
            add_in(q, info[q]["label"], "new_plain", False)
        elif quota("new_duplicate") and take(q):
            add_in(q, info[q]["label"], "new_duplicate", False)
            add_in(q, org_variant(info[q]["label"], n), "new_duplicate", False, variant=1)
            n += 1
        elif len(db) < sum(r["matched"] for r in incoming) + ORG_DISTRACTORS + 40 and take(q):
            add_db(q)  # distractor: in the DB, never mentioned
    return db, incoming, [{"trap": t, "planned": k} for t, k in ORG_PLAN.items()]


def build_people(refresh: bool) -> tuple[list[dict], list[dict], list[dict]]:
    pool = defaultdict(set)
    for r in sparql("people_pool", PEOPLE_POOL, refresh):
        pool[r["label"]].add(qid(r["item"]))
    label_of = {q: lab for lab, qs in pool.items() for q in qs}
    same = defaultdict(set)
    for i, chunk in batched(sorted(pool), 300):
        for r in sparql(f"people_same_label_{i:02d}", same_label_query(chunk, people=True), refresh):
            same[r["label"]].add(qid(r["item"]))
    groups = [sorted(qs) for lab, qs in sorted(same.items()) if len(qs) == 2]

    want = set()
    for g in shuffled(groups, "namesakes")[:200]:
        want |= set(g)
    plain = shuffled(label_of, "plain")[:450]
    want |= set(plain)
    info = details("person", sorted(want), refresh)
    links = {q: person_links(e) for q, e in info.items()}

    used: set[str] = set()
    owners: dict[str, str] = {}
    db, incoming = [], []

    def take(*qs: str, db_only: tuple[str, ...] = ()) -> bool:
        """Claim entities: all or none, each owning links nobody else has. Entities that only sit in the DB
        (db_only) need a description but no links; the rest need enough links to score link accuracy."""
        mine = [v for q in qs if q in links for vs in links[q].values() for v in vs]
        if any(q in used or not described(info.get(q)) for q in qs) \
                or any(not usable(info.get(q), links.get(q, {})) for q in qs if q not in db_only) \
                or len(mine) != len(set(mine)) or any(v in owners for v in mine):
            return False
        used.update(qs)
        owners.update({v: "taken" for v in mine})
        return True

    def add_db(q: str) -> None:
        db.append({"qid": q, "name": info[q]["label"], "description": person_db_text(info[q]),
                   **{f: (v[0] if v else "") for f, v in links[q].items()}})

    def add_in(q: str, name: str, trap: str, matched: bool, variant: int = 0) -> None:
        incoming.append({"qid": q, "name": name, "text": person_incoming_text(info[q], variant), "trap": trap,
                         "matched": matched, "links": links[q]})

    def quota(trap: str) -> int:
        return PEOPLE_PLAN[trap] - sum(r["trap"] == trap for r in incoming) // (2 if trap == "new_duplicate" else 1)

    for a, b in shuffled(groups, "namesakes"):
        if a in info and b in info:
            if not usable(info[b], links[b]):
                a, b = b, a  # the incoming one is the one whose links we can score
            if quota("new_namesake") and take(a, b, db_only=(a,)):
                add_db(a)
                add_in(b, info[b]["label"], "new_namesake", False)
            elif quota("match_homonym") and has_facts(info[b]) and take(a, b, db_only=(a, b)):
                add_db(a)
                add_db(b)
                add_in(b, info[b]["label"], "match_homonym", True)
    n = 0
    for q in plain:
        if q not in info:
            continue
        if quota("match_exact") and take(q):
            add_db(q)
            add_in(q, info[q]["label"], "match_exact", True)
        elif quota("match_variant") and take(q) and person_key(person_variant(info[q]["label"], n)) != "":
            add_db(q)
            add_in(q, person_variant(info[q]["label"], n), "match_variant", True)
            n += 1
        elif quota("new_plain") and take(q):
            add_in(q, info[q]["label"], "new_plain", False)
        elif quota("new_duplicate") and take(q):
            add_in(q, info[q]["label"], "new_duplicate", False)
            add_in(q, person_variant(info[q]["label"], n), "new_duplicate", False, variant=1)
            n += 1
        elif len(db) < sum(r["matched"] for r in incoming) + PEOPLE_DISTRACTORS + 20 and take(q):
            add_db(q)
    return db, incoming, [{"trap": t, "planned": k} for t, k in PEOPLE_PLAN.items()]


# ------------------------------------------------------------------ write

def write(kind: str, prefix: str, db: list[dict], incoming: list[dict]) -> dict:
    fields = ["domain", "linkedin", "crunchbase", "x"] if kind == "organizations" else ["linkedin", "crunchbase", "x"]
    db = shuffled(db, f"{kind}-db-order")
    db_id = {r["qid"]: f"{prefix}{i + 1:04d}" for i, r in enumerate(db)}
    incoming = shuffled(incoming, f"{kind}-in-order")
    for i, r in enumerate(incoming):
        r["id"] = f"in_{prefix}{i + 1:04d}"
    first_new = {}
    for r in incoming:
        if not r["matched"]:
            first_new.setdefault(r["qid"], r["id"])

    def dump(path: Path, cols: list[str], rows: list[dict]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, cols, lineterminator="\n")
            w.writeheader()
            w.writerows(rows)

    dump(OUT / "db" / f"{kind}.csv", ["id", "name", "description", *fields],
         [{"id": db_id[r["qid"]], "name": r["name"], "description": r["description"],
           **{f: r[f] for f in fields}} for r in db])
    dump(OUT / "input" / f"{kind}.csv", ["id", "name", "text"],
         [{"id": r["id"], "name": r["name"], "text": r["text"]} for r in incoming])
    # Gold: several accepted values per link field are joined with "|" (Wikidata sometimes lists two).
    gold = []
    for r in incoming:
        row = {"id": r["id"], "match_id": db_id[r["qid"]] if r["matched"] else "NEW",
               "dup_of": "" if r["matched"] or first_new[r["qid"]] == r["id"] else first_new[r["qid"]],
               "trap": r["trap"], "wikidata": r["qid"]}
        row.update({f: "" if r["matched"] else "|".join(r["links"][f]) for f in fields})
        gold.append(row)
    dump(OUT / "gold" / f"{kind}.csv", ["id", "match_id", "dup_of", *fields, "trap", "wikidata"], gold)
    counts = defaultdict(int)
    for r in incoming:
        counts[r["trap"]] += 1
    return {"db_rows": len(db), "incoming_rows": len(incoming), "traps": dict(sorted(counts.items()))}


def main() -> None:
    ap = argparse.ArgumentParser(description="Build the benchmark CSVs from Wikidata snapshots.")
    ap.add_argument("--refresh", action="store_true", help="re-query Wikidata instead of using benchmark/raw/")
    a = ap.parse_args()
    db_o, in_o, _ = build_orgs(a.refresh)
    db_p, in_p, _ = build_people(a.refresh)
    stats = {"organizations": write("organizations", "o", db_o, in_o),
             "people": write("people", "p", db_p, in_p)}
    (OUT / "stats.json").write_text(json.dumps(stats, indent=2) + "\n")
    print(json.dumps(stats, indent=2))


if __name__ == "__main__":
    main()
