"""Stages 1-3: gather web evidence, shortlist candidates, decide match or NEW."""
from __future__ import annotations

import json
import re

from . import prompts
from .normalize import LEGAL_FORMS
from .records import Database, Record
from .retrieve import Retriever, link_hits
from .services import LLM, Search

MATCH_MIN_CONF = 0.55  # an LLM "match" below this is treated as NEW: a wrong merge loses a real entity

# Words that say nothing about which entity this is; dropping them leaves room for the useful ones.
STOP = {"a", "an", "and", "the", "of", "for", "in", "on", "to", "with", "at", "from", "as", "by", "is", "are",
        "its", "it", "this", "that", "who", "which", "company", "organization", "organisation", "based",
        "founded", "established", "operates", "out", "profile", "associated", "born", "previously", "inc",
        "ltd", "provider", "platform", "firm"}


def clip(s: str, n: int) -> str:
    s = re.sub(r"\s+", " ", s or "").strip()
    return s if len(s) <= n else s[: n - 1] + "…"


def query_name(name: str) -> str:
    """Name for a quoted search. A trailing legal form is dropped (pages say "Oatly", not "Oatly AB"), and
    Serper rejects a quoted domain-like name ("acme.io" gives HTTP 400), so a trailing TLD goes and other dots
    become spaces."""
    toks = name.replace('"', "").replace(",", " ").split()
    while len(toks) > 1 and re.sub(r"\W", "", toks[-1].lower()) in LEGAL_FORMS:
        toks.pop()
    name = re.sub(r"\.(io|ai|com|co|net|org|app|dev)$", "", " ".join(toks), flags=re.I)
    return re.sub(r"\s+", " ", name.replace(".", " ")).strip()


def evidence_query(rec: Record) -> str:
    words = [w for w in re.findall(r"[A-Za-z0-9&-]+", rec.text) if w.lower() not in STOP and not w.isdigit()]
    return f'"{query_name(rec.name)}" {" ".join(words[:6])}'.strip()


def gather_evidence(rec: Record, search: Search) -> None:
    rec.evidence = search.search(evidence_query(rec)) or []


def shortlist(db: Database, retriever: Retriever, rec: Record) -> None:
    rec.link_hits = link_hits(db, rec)
    rec.candidates = retriever.retrieve(rec)


def fallback_match(db: Database, rec: Record) -> tuple[str, float, str]:
    """Deterministic rules for when the LLM is unavailable. Conservative: NEW unless the name settles it."""
    exact = [c for c in rec.candidates if db.by_id[c["id"]]["_key"] == rec.key]
    if len(exact) == 1:
        return exact[0]["id"], 0.6, "rule: unique exact name"
    if len(exact) > 1:
        best = max(exact, key=lambda c: (c["link_hit"], c["text_sim"]))
        return best["id"], 0.5, "rule: exact name, best supporting evidence"
    return "NEW", 0.5, "rule: no exact name in the database"


def decide(db: Database, rec: Record, llm: LLM) -> None:
    if not rec.candidates:
        rec.match_id, rec.confidence, rec.reason = "NEW", 0.9, "no candidates in the database"
        return
    kind = db.kind
    candidates = [{"id": c["id"], "name": c["name"], "description": clip(c["description"], 300),
                   **{f: c[f] for f in ("domain", "linkedin") if c.get(f)}} for c in rec.candidates]
    user = json.dumps({
        "incoming": {"name": rec.name, "text": rec.text},
        "candidates": candidates,
        "link_hits": rec.link_hits,
        "web_results": [{"title": clip(h["title"], 110), "url": h["link"], "snippet": clip(h["snippet"], 220)}
                        for h in rec.evidence[:8]],
    }, ensure_ascii=False)
    out = llm.complete_json(prompts.MATCH[kind], user, max_tokens=250)
    mid = str((out or {}).get("match_id", "")).strip()
    valid = {c["id"] for c in rec.candidates}
    if out is None or (mid != "NEW" and mid not in valid):  # no answer, or an id we never offered
        rec.match_id, rec.confidence, rec.reason = fallback_match(db, rec)
        return
    try:
        conf = float(out.get("confidence") or 0)
    except (TypeError, ValueError):
        conf = 0.0
    if mid != "NEW" and conf < MATCH_MIN_CONF:
        mid = "NEW"
    rec.match_id, rec.confidence, rec.reason = mid, conf, clip(str(out.get("reason", "")), 240)
