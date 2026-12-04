"""Candidate retrieval: a cheap, generous shortlist of DB rows for the LLM to choose from.

Three signals, so that one blind spot does not lose the right row:
  * fuzzy name similarity (catches casing, suffix and spelling variants),
  * TF-IDF similarity of name + description (catches renames whose names share nothing),
  * link hits: DB rows whose own website/LinkedIn/Crunchbase/X appeared in this record's search results.
"""
from __future__ import annotations

from typing import Any

from rapidfuzz import fuzz, process
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import linear_kernel

from .normalize import canon, link_fields
from .records import Database, Record

MAX_CANDIDATES = 10


class Retriever:
    def __init__(self, db: Database):
        self.db = db
        self.keys = [r["_key"] for r in db.rows]
        self.index = {r["id"]: i for i, r in enumerate(db.rows)}
        self.tfidf = TfidfVectorizer(stop_words="english", ngram_range=(1, 2), sublinear_tf=True)
        self.matrix = self.tfidf.fit_transform([f"{r['name']} {r['description']}" for r in db.rows])

    def name_scores(self, key: str, limit: int = 8) -> dict[int, float]:
        return {i: s / 100 for _, s, i in process.extract(key, self.keys, scorer=fuzz.WRatio, limit=limit)}

    def text_scores(self, text: str, limit: int = 5) -> dict[int, float]:
        sims = linear_kernel(self.tfidf.transform([text]), self.matrix).ravel()
        return {int(i): float(sims[i]) for i in sims.argsort()[::-1][:limit]}

    def retrieve(self, rec: Record) -> list[dict[str, Any]]:
        names = self.name_scores(rec.key)
        texts = self.text_scores(f"{rec.name} {rec.text}")
        for db_id in self.db.by_key.get(rec.key, []):  # every exact-name row, even past the fuzzy top-k
            names[self.index[db_id]] = 1.0
        hits = {self.index[db_id] for db_id in rec.link_hits if db_id in self.index}
        out = []
        for i in set(names) | set(texts) | hits:
            n, t = names.get(i, 0.0), texts.get(i, 0.0)
            if n < 0.6 and t < 0.12 and i not in hits:
                continue  # too weak to be worth the LLM's attention
            row = self.db.rows[i]
            out.append({"id": row["id"], "name": row["name"], "description": row["description"],
                        **{f: row.get(f, "") for f in link_fields(self.db.kind)},
                        "name_sim": round(n, 3), "text_sim": round(t, 3), "link_hit": i in hits})
        out.sort(key=lambda c: (-c["link_hit"], -(c["name_sim"] + c["text_sim"]), c["id"]))
        return out[:MAX_CANDIDATES]


def link_hits(db: Database, rec: Record) -> list[str]:
    """DB ids whose own link equals a URL in this record's search results (strong identity evidence)."""
    found: list[str] = []
    for hit in rec.evidence:
        for f in link_fields(db.kind):
            url = canon(f, hit["link"], db.kind)
            owner = db.owner_of(url) if url else None
            if owner and owner not in found:
                found.append(owner)
    return found
