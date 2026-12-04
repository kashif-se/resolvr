"""Retries, Retry-After, non-retryable errors, the circuit breaker and the time budget."""
import httpx

from resolvr.retry import Guard, Usage, post_json


def client(responses: list[httpx.Response]) -> tuple[httpx.Client, list[int]]:
    seen: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(1)
        return responses.pop(0) if len(responses) > 1 else responses[0]

    return httpx.Client(transport=httpx.MockTransport(handler)), seen


def call(http: httpx.Client, guard: Guard | None = None, usage: Usage | None = None, sleeps: list | None = None):
    return post_json(http, "https://api.test/x", headers={}, body={}, service="svc", guard=guard or Guard(),
                     usage=usage or Usage(), sleep=(sleeps.append if sleeps is not None else lambda s: None))


def test_429_with_retry_after_then_success():
    http, seen = client([httpx.Response(429, headers={"retry-after": "2"}), httpx.Response(200, json={"ok": 1})])
    usage, sleeps = Usage(), []
    assert call(http, usage=usage, sleeps=sleeps) == {"ok": 1}
    assert len(seen) == 2 and usage.retries == 1
    assert 1.5 <= sleeps[0] <= 2.5  # Retry-After honoured, with jitter


def test_5xx_retried_until_attempts_run_out():
    http, seen = client([httpx.Response(503)])
    assert call(http) is None
    assert len(seen) == 5


def test_400_is_not_retried():
    http, seen = client([httpx.Response(400, text="bad query")])
    usage = Usage()
    assert call(http, usage=usage) is None
    assert len(seen) == 1 and "HTTP 400" in usage.notes[0]


def test_network_error_retried():
    calls = []

    def handler(request):
        calls.append(1)
        if len(calls) < 3:
            raise httpx.ConnectError("down")
        return httpx.Response(200, json={"ok": True})

    assert call(httpx.Client(transport=httpx.MockTransport(handler))) == {"ok": True}
    assert len(calls) == 3


def test_circuit_breaker_stops_calls_to_a_dead_service():
    http, seen = client([httpx.Response(500)])
    guard, usage = Guard(breaker_after=3), Usage()
    for _ in range(10):
        assert call(http, guard=guard, usage=usage) is None
    assert len(seen) == 3 * 5  # three failed calls of five attempts, then nothing
    assert any("circuit open" in n for n in usage.notes)


def test_time_budget_stops_new_calls():
    now = [0.0]
    guard = Guard(budget_s=10, clock=lambda: now[0])
    http, seen = client([httpx.Response(200, json={})])
    assert call(http, guard=guard) == {}
    now[0] = 11
    assert call(http, guard=guard) is None
    assert len(seen) == 1
