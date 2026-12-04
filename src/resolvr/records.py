"""Records, the existing database, and CSV input/output.

File layout (one CSV per entity kind, `organizations` or `people`):
    db/<kind>.csv      id, name, description, [domain,] linkedin, crunchbase, x
    input/<kind>.csv   id, name, text
    out/<kind>.csv     id, match_id, dup_of, [domain,] linkedin, crunchbase, x
"""
from __future__ import annotations

import csv
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .normalize import link_fields, link_id, name_key

KINDS = ["organizations", "people"]


def read_csv(path: str | Path) -> list[dict[str, str]]:
    with open(path, newline="", encoding="utf-8-sig") as fh:
        return [{(k or "").strip(): (v or "").strip() for k, v in row.items()} for row in csv.DictReader(fh)]


@dataclass
class Record:
    """One incoming row plus everything the pipeline learns about it."""
    id: str
    name: str
    text: str
    kind: str
    key: str = ""
    evidence: list[dict[str, str]] = field(default_factory=list)   # search hits
    link_hits: list[str] = field(default_factory=list)              # DB ids whose own link showed up in evidence
    candidates: list[dict[str, Any]] = field(default_factory=list)
    match_id: str = "NEW"
    confidence: float = 0.0
    reason: str = ""
    dup_of: str = ""
    links: dict[str, str] = field(default_factory=dict)
    link_conf: dict[str, float] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.key = self.key or name_key(self.kind, self.name)


class Database:
    """The existing records, indexed by id, by name key and by every normalised link they own."""

    def __init__(self, rows: list[dict[str, str]], kind: str):
        self.kind = kind
        self.rows = rows
        self.by_id = {r["id"]: r for r in rows}
        self.by_key: dict[str, list[str]] = {}
        self.by_link: dict[str, str] = {}
        for r in rows:
            r["_key"] = name_key(kind, r["name"])
            self.by_key.setdefault(r["_key"], []).append(r["id"])
            for f in link_fields(kind):
                if lid := link_id(r.get(f, "")):
                    self.by_link.setdefault(lid, r["id"])

    def owner_of(self, url: str) -> str | None:
        """The DB id that owns this link, if any."""
        return self.by_link.get(link_id(url))


def load(db_dir: str | Path, input_dir: str | Path, kind: str) -> tuple[Database, list[Record]]:
    db = Database(read_csv(Path(db_dir) / f"{kind}.csv"), kind)
    recs = [Record(r["id"], r["name"], r.get("text", ""), kind) for r in read_csv(Path(input_dir) / f"{kind}.csv")]
    return db, recs


def write_output(path: str | Path, kind: str, recs: list[Record]) -> None:
    fields = link_fields(kind)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, ["id", "match_id", "dup_of", *fields], lineterminator="\n")
        w.writeheader()
        for r in recs:
            row = {"id": r.id, "match_id": r.match_id, "dup_of": r.dup_of}
            # Links are only for new entities: a matched record already has its links in the DB.
            row.update({f: r.links.get(f, "") if r.match_id == "NEW" else "" for f in fields})
            w.writerow(row)
