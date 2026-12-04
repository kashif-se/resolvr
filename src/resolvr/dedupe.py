"""Stage 5: find duplicates among the NEW records (two mentions of the same new entity).

Only plausible pairs go to the LLM (similar names or a shared link), then union-find turns pairwise
verdicts into groups. Every member points dup_of at the group's first row and the group shares one set of
links, so the output never says "same entity" and "different website" at the same time.
"""
from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Callable, Iterable

from rapidfuzz import fuzz

from . import prompts
from .normalize import link_fields, link_id
from .records import Record
from .services import LLM

SAME_MIN_CONF = 0.6


def similar_names(a: Record, b: Record) -> bool:
    if a.key == b.key or fuzz.ratio(a.key, b.key) >= 90:
        return True
    ta, tb = a.key.split(), b.key.split()
    if not ta or not tb:
        return False
    if a.kind == "people":
        # Same surname is enough to ask: "Bill Smith" / "William Smith" / "W. Smith" are all plausible.
        return ta[-1] == tb[-1]
    return set(ta) <= set(tb) or set(tb) <= set(ta)


def shared_link(a: Record, b: Record) -> bool:
    return any(a.links.get(f) and link_id(a.links[f]) == link_id(b.links.get(f, "")) for f in link_fields(a.kind))


def conflicting_links(a: Record, b: Record) -> bool:
    return any(a.links.get(f) and b.links.get(f) and link_id(a.links[f]) != link_id(b.links[f])
               for f in link_fields(a.kind))


def same_entity(a: Record, b: Record, llm: LLM) -> bool:
    def side(r: Record) -> dict[str, object]:
        return {"name": r.name, "text": r.text, "links_found": r.links}

    user = json.dumps({"A": side(a), "B": side(b)}, ensure_ascii=False)
    out = llm.complete_json(prompts.SAME.format(kind=a.kind), user, max_tokens=120)
    if out is None:  # fallback: identical name keys and no contradicting links
        return a.key == b.key and not conflicting_links(a, b)
    try:
        return bool(out.get("same")) and float(out.get("confidence") or 0) >= SAME_MIN_CONF
    except (TypeError, ValueError):
        return False


def dedupe(new: list[Record], llm: LLM, pmap: Callable[[Callable, Iterable], list]) -> int:
    """Link duplicate NEW records in place. Returns the number of duplicate groups."""
    pairs = [(a, b) for i, a in enumerate(new) for b in new[i + 1:] if similar_names(a, b) or shared_link(a, b)]
    verdicts = pmap(lambda p: same_entity(p[0], p[1], llm), pairs)

    parent = {r.id: r.id for r in new}

    def root(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]  # path halving keeps the trees flat
            x = parent[x]
        return x

    for (a, b), same in zip(pairs, verdicts, strict=True):
        if same:
            parent[root(b.id)] = root(a.id)
    groups: dict[str, list[Record]] = defaultdict(list)
    for r in new:  # `new` is in input order, so members[0] is the earliest row
        groups[root(r.id)].append(r)

    for members in groups.values():
        if len(members) == 1:
            continue
        for f in link_fields(members[0].kind):
            best = max(members, key=lambda r: r.link_conf.get(f, -1.0))
            for m in members:
                if f in best.links:
                    m.links[f], m.link_conf[f] = best.links[f], best.link_conf[f]
                else:
                    m.links.pop(f, None)
        for m in members[1:]:
            m.dup_of = members[0].id
    return sum(len(g) > 1 for g in groups.values())
