"""The three outside services behind small interfaces: an LLM, a web search and a page fetcher.

The pipeline only sees the Protocols, so tests swap in fakes and another provider is one class away.
Each concrete client answers from the cache first and never makes a network call when offline, which
makes a cached run fully reproducible without keys.
"""
from __future__ import annotations

import json
import os
import re
import threading
from dataclasses import dataclass, field
from typing import Any, Protocol, TypedDict

import httpx

from .cache import Cache
from .normalize import canon
from .retry import Guard, Usage, post_json

DEFAULT_MODEL = "openai/gpt-4.1-mini"
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
SERPER_URL = "https://google.serper.dev/search"


class Hit(TypedDict):
    title: str
    link: str
    snippet: str


class Page(TypedDict):
    final_url: str
    social: list[str]  # links on the page that point at LinkedIn, Crunchbase or X


class LLM(Protocol):
    def complete_json(self, system: str, user: str, *, max_tokens: int = 300) -> dict[str, Any] | None: ...


class Search(Protocol):
    def search(self, query: str) -> list[Hit] | None: ...


class Fetcher(Protocol):
    def page(self, url: str) -> Page | None: ...


@dataclass
class Services:
    llm: LLM
    search: Search
    fetch: Fetcher
    usage: Usage = field(default_factory=Usage)


# ------------------------------------------------------------------ OpenRouter

class OpenRouterLLM:
    def __init__(self, http: httpx.Client, cache: Cache, guard: Guard, usage: Usage, *, key: str,
                 model: str = DEFAULT_MODEL, online: bool = True, concurrency: int = 8):
        self.http, self.cache, self.guard, self.usage = http, cache, guard, usage
        self.key, self.model, self.online = key, model, online and bool(key)
        self.slots = threading.BoundedSemaphore(concurrency)

    def complete_json(self, system: str, user: str, *, max_tokens: int = 300) -> dict[str, Any] | None:
        k = Cache.key("llm", {"model": self.model, "system": system, "user": user, "max_tokens": max_tokens})
        if (hit := self.cache.get(k)) is not None:
            self.usage.add(llm_cached=1)
            return hit
        if not self.online:
            return None
        body = {"model": self.model, "temperature": 0, "max_tokens": max_tokens,
                "response_format": {"type": "json_object"}, "usage": {"include": True},
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
        headers = {"Authorization": f"Bearer {self.key}", "X-Title": "resolvr"}
        with self.slots:
            for _ in range(2):  # one more try if the model returns something that is not a JSON object
                data = post_json(self.http, OPENROUTER_URL, headers=headers, body=body, service="llm",
                                 guard=self.guard, usage=self.usage)
                if data is None:
                    break
                self._count(data)
                if (parsed := parse_json_object(message_text(data))) is not None:
                    self.cache.put(k, "llm", parsed)
                    return parsed
        self.usage.add(llm_failed=1)
        return None

    def _count(self, data: dict[str, Any]) -> None:
        u = data.get("usage") or {}
        p, c = int(u.get("prompt_tokens") or 0), int(u.get("completion_tokens") or 0)
        # OpenRouter reports the real charge in usage.cost; list price of gpt-4.1-mini only as a fallback.
        cost = float(u["cost"]) if u.get("cost") is not None else 0.4e-6 * p + 1.6e-6 * c
        self.usage.add(llm_calls=1, prompt_tokens=p, completion_tokens=c, usd=cost)


def message_text(data: dict[str, Any]) -> str:
    try:
        return data["choices"][0]["message"]["content"] or ""
    except (KeyError, IndexError, TypeError):
        return ""


def parse_json_object(text: str) -> dict[str, Any] | None:
    """Models sometimes wrap JSON in a code fence or a sentence; take the outermost {...}."""
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        return None
    try:
        v = json.loads(m.group(0))
    except json.JSONDecodeError:
        return None
    return v if isinstance(v, dict) else None


# ------------------------------------------------------------------ Serper (Google results)

class SerperSearch:
    def __init__(self, http: httpx.Client, cache: Cache, guard: Guard, usage: Usage, *, key: str,
                 online: bool = True, concurrency: int = 5):
        self.http, self.cache, self.guard, self.usage = http, cache, guard, usage
        self.key, self.online = key, online and bool(key)
        self.slots = threading.BoundedSemaphore(concurrency)

    def search(self, query: str) -> list[Hit] | None:
        k = Cache.key("search", {"q": query, "num": 10})
        if (hit := self.cache.get(k)) is not None:
            self.usage.add(search_cached=1)
            return hit
        if not self.online:
            return None
        with self.slots:
            data = post_json(self.http, SERPER_URL, headers={"X-API-KEY": self.key}, body={"q": query, "num": 10},
                             service="search", guard=self.guard, usage=self.usage)
        if data is None:
            self.usage.add(search_failed=1)
            return None
        self.usage.add(search_calls=1, search_credits=int(data.get("credits") or 1))
        hits: list[Hit] = [{"title": o.get("title", ""), "link": o.get("link", ""), "snippet": o.get("snippet", "")}
                           for o in data.get("organic", [])]
        kg = data.get("knowledgeGraph") or {}
        if kg.get("website"):  # Google's knowledge panel names the official site directly
            hits.insert(0, {"title": f"[knowledge panel] {kg.get('title', '')}", "link": kg["website"],
                            "snippet": kg.get("description", "")})
        self.cache.put(k, "search", hits)
        return hits


# ------------------------------------------------------------------ plain page fetch

class WebFetcher:
    """GET a public page (an organization's own homepage) and keep only its social links."""

    def __init__(self, http: httpx.Client, cache: Cache, guard: Guard, usage: Usage, *, online: bool = True,
                 concurrency: int = 8):
        self.http, self.cache, self.guard, self.usage, self.online = http, cache, guard, usage, online
        self.slots = threading.BoundedSemaphore(concurrency)

    def page(self, url: str) -> Page | None:
        k = Cache.key("fetch", {"url": url})
        if (hit := self.cache.get(k)) is not None:
            self.usage.add(fetch_cached=1)
            return hit if hit.get("final_url") else None
        if not self.online or not self.guard.allows("web"):
            return None
        with self.slots:
            self.usage.add(fetches=1)
            try:
                resp = self.http.get(url, timeout=12)
                html = resp.text[:800_000] if resp.status_code < 400 else ""
                hrefs = set(re.findall(r'href=["\']([^"\']+)["\']', html))
                social = sorted({u for h in hrefs for f in ("linkedin", "crunchbase", "x")
                                 if (u := canon(f, h, "organizations"))})
                page: Page = {"final_url": str(resp.url) if html else "", "social": social}
            except (httpx.HTTPError, ValueError, UnicodeDecodeError):
                self.usage.add(fetch_failed=1)
                page = {"final_url": "", "social": []}
        # Failures are cached too, so a re-run sees the same evidence and its LLM calls hit the cache.
        # ponytail: a site that was down once stays down in this cache; add a TTL if the cache lives for weeks.
        self.cache.put(k, "fetch", page)
        return page if page["final_url"] else None


def build_services(cache: Cache, *, model: str = DEFAULT_MODEL, offline: bool = False,
                   budget_s: float = 600) -> tuple[Services, httpx.Client]:
    """Real clients. Keys come from the environment only. Offline (or no key) means cache-only."""
    usage, guard = Usage(), Guard(budget_s)
    http = httpx.Client(timeout=httpx.Timeout(60, connect=15), follow_redirects=True,
                        headers={"User-Agent": "Mozilla/5.0 (compatible; resolvr/0.1)"})
    llm = OpenRouterLLM(http, cache, guard, usage, key=os.environ.get("OPENROUTER_API_KEY", ""), model=model,
                        online=not offline)
    search = SerperSearch(http, cache, guard, usage, key=os.environ.get("SERPER_API_KEY", ""), online=not offline)
    fetch = WebFetcher(http, cache, guard, usage, online=not offline)
    return Services(llm, search, fetch, usage), http
