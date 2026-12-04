"""The real clients against a mocked HTTP layer: caching, offline mode, spend tracking."""
import json

import httpx

from resolvr.cache import Cache
from resolvr.retry import Guard, Usage
from resolvr.services import OpenRouterLLM, SerperSearch, WebFetcher, parse_json_object


def llm_response(content: str, cost: float = 0.001) -> httpx.Response:
    return httpx.Response(200, json={"choices": [{"message": {"content": content}}],
                                     "usage": {"prompt_tokens": 100, "completion_tokens": 10, "cost": cost}})


def make(handler, **kw):
    http = httpx.Client(transport=httpx.MockTransport(handler))
    cache, usage = Cache(":memory:"), Usage()
    return OpenRouterLLM(http, cache, Guard(), usage, key="k", **kw), cache, usage, http


def test_llm_cache_hit_makes_no_second_request():
    sent = []

    def handler(request):
        sent.append(json.loads(request.content))
        return llm_response('{"answer": 42}')

    llm, _, usage, _ = make(handler)
    assert llm.complete_json("sys", "user") == {"answer": 42}
    assert llm.complete_json("sys", "user") == {"answer": 42}
    assert len(sent) == 1 and usage.llm_cached == 1
    assert usage.usd == 0.001 and usage.prompt_tokens == 100  # spend comes from the usage field


def test_llm_retries_unparsable_answer_once():
    answers = ["not json at all", '```json\n{"ok": true}\n```']
    llm, _, usage, _ = make(lambda r: llm_response(answers.pop(0)))
    assert llm.complete_json("s", "u") == {"ok": True}
    assert usage.llm_calls == 2


def test_llm_failure_returns_none_and_is_counted(monkeypatch):
    monkeypatch.setattr("resolvr.retry.time.sleep", lambda s: None)
    llm, _, usage, _ = make(lambda r: httpx.Response(500))
    assert llm.complete_json("s", "u") is None
    assert usage.llm_failed == 1


def test_offline_llm_uses_cache_but_never_the_network():
    def handler(request):
        raise AssertionError("network used offline")

    llm, cache, usage, http = make(handler, online=False)
    assert llm.complete_json("s", "u") is None
    k = Cache.key("llm", {"model": llm.model, "system": "s", "user": "u", "max_tokens": 300})
    cache.put(k, "llm", {"cached": True})
    assert llm.complete_json("s", "u") == {"cached": True}


def test_search_keeps_knowledge_panel_and_counts_credits():
    def handler(request):
        return httpx.Response(200, json={"organic": [{"title": "A", "link": "https://a.com", "snippet": "s"}],
                                         "knowledgeGraph": {"title": "Acme", "website": "https://acme.com"},
                                         "credits": 1})

    http, usage = httpx.Client(transport=httpx.MockTransport(handler)), Usage()
    s = SerperSearch(http, Cache(":memory:"), Guard(), usage, key="k")
    hits = s.search("acme")
    assert [h["link"] for h in hits] == ["https://acme.com", "https://a.com"]
    s.search("acme")
    assert usage.search_credits == 1 and usage.search_cached == 1


def test_fetcher_keeps_only_social_links_and_caches_failures():
    html = '<a href="https://twitter.com/acme">x</a><a href="/about">a</a><a href="https://linkedin.com/company/acme">'
    calls = []

    def handler(request):
        calls.append(str(request.url))
        if "down" in str(request.url):
            raise httpx.ConnectError("no route")
        return httpx.Response(200, text=html)

    http, usage = httpx.Client(transport=httpx.MockTransport(handler)), Usage()
    f = WebFetcher(http, Cache(":memory:"), Guard(), usage)
    page = f.page("https://acme.com")
    assert page and page["social"] == ["https://www.linkedin.com/company/acme", "https://x.com/acme"]
    assert f.page("https://down.example") is None
    assert f.page("https://down.example") is None
    assert calls.count("https://down.example") == 1  # the failure was cached


def test_parse_json_object():
    assert parse_json_object('Sure! {"a": 1}') == {"a": 1}
    assert parse_json_object("[1, 2]") is None
    assert parse_json_object("") is None
