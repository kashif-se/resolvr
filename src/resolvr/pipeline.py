"""The pipeline: evidence -> candidates -> match -> enrich NEW -> dedupe NEW.

Each stage runs over all records in a thread pool (the work is network-bound). Rate limits live in the
clients, so the pool size only bounds how many records are in flight.
"""
from __future__ import annotations

from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from .dedupe import dedupe
from .enrich import enrich
from .match import decide, gather_evidence, shortlist
from .records import Database, Record
from .retrieve import Retriever
from .services import Services


def make_pmap(workers: int) -> Callable[[Callable[[Any], Any], Iterable[Any]], list[Any]]:
    def pmap(fn: Callable[[Any], Any], items: Iterable[Any]) -> list[Any]:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            return list(pool.map(fn, items))
    return pmap


def resolve(db: Database, recs: list[Record], svc: Services, *, workers: int = 12,
            log: Callable[[str], None] = print) -> list[Record]:
    pmap = make_pmap(workers)
    kind = db.kind

    pmap(lambda r: gather_evidence(r, svc.search), recs)
    retriever = Retriever(db)
    for r in recs:
        shortlist(db, retriever, r)
    log(f"{kind}: evidence and candidates for {len(recs)} records")

    pmap(lambda r: decide(db, r, svc.llm), recs)
    new = [r for r in recs if r.match_id == "NEW"]
    log(f"{kind}: {len(recs) - len(new)} matched, {len(new)} NEW")

    pmap(lambda r: enrich(r, db, svc), new)
    log(f"{kind}: links found for {sum(bool(r.links) for r in new)} of {len(new)} NEW records")

    groups = dedupe(new, svc.llm, pmap)
    log(f"{kind}: {groups} duplicate groups among NEW records")
    return recs
