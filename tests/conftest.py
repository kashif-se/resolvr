"""Fakes for the three services, so the whole pipeline runs in tests without a network or keys."""
from __future__ import annotations

from typing import Any

import pytest

from resolvr.records import Database, Record
from resolvr.services import Hit, Page, Services


class FakeLLM:
    """Answers by prompt type with simple, predictable rules. `broken` names make every call fail."""

    def __init__(self, broken: tuple[str, ...] = ()):
        self.calls = 0
        self.broken = broken

    def complete_json(self, system: str, user: str, *, max_tokens: int = 300) -> dict[str, Any] | None:
        import json

        self.calls += 1
        if any(b in user for b in self.broken):
            return None
        data = json.loads(user)
        if "candidates" in data:  # match
            name = data["incoming"]["name"].lower()
            same = [c for c in data["candidates"] if c["name"].lower() == name]
            return {"match_id": same[0]["id"] if same else "NEW", "confidence": 0.9, "reason": "fake"}
        if "options" in data:  # links: take the first option of every field
            opts = data["options"]
            return {**{f: next(iter(v), None) for f, v in opts.items()}, "confidence": {f: 0.9 for f in opts}}
        a, b = data["A"]["name"].lower(), data["B"]["name"].lower()  # dedupe
        return {"same": a.split()[0] == b.split()[0], "confidence": 0.9, "reason": "fake"}


class FakeSearch:
    def __init__(self, results: dict[str, list[Hit]] | None = None):
        self.results = results or {}
        self.queries: list[str] = []

    def search(self, query: str) -> list[Hit] | None:
        self.queries.append(query)
        for needle, hits in self.results.items():
            if needle in query:
                return hits
        return []


class FakeFetch:
    def __init__(self, pages: dict[str, Page] | None = None):
        self.pages = pages or {}

    def page(self, url: str) -> Page | None:
        return self.pages.get(url)


def hit(link: str, title: str = "t") -> Hit:
    return {"title": title, "link": link, "snippet": ""}


@pytest.fixture
def org_db() -> Database:
    rows = [
        {"id": "o1", "name": "Acme Robotics", "description": "Industrial robots maker in Germany.",
         "domain": "acme-robotics.de", "linkedin": "https://www.linkedin.com/company/acme-robotics",
         "crunchbase": "", "x": ""},
        {"id": "o2", "name": "Northwind Capital", "description": "Venture capital firm in London.",
         "domain": "northwind.vc", "linkedin": "", "crunchbase": "", "x": ""},
        {"id": "o3", "name": "Globex Holdings", "description": "Parent company of Globex brands.",
         "domain": "globex.com", "linkedin": "", "crunchbase": "", "x": ""},
    ]
    return Database(rows, "organizations")


@pytest.fixture
def services() -> Services:
    return Services(FakeLLM(), FakeSearch(), FakeFetch())


def org(id_: str, name: str, text: str = "") -> Record:
    return Record(id_, name, text, "organizations")
