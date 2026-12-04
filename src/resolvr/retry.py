"""Resilient HTTP calls: retries with backoff, a run-wide time budget and a per-service circuit breaker.

A call that finally fails returns None instead of raising. Every caller has a deterministic fallback for
None, so one bad call (or a whole service going down) never stops the run.
"""
from __future__ import annotations

import random
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import httpx

RETRYABLE = {408, 409, 425, 429, 500, 502, 503, 504, 520, 522, 524, 529}


@dataclass
class Usage:
    """Counters for one run, written to stats.json. Updated from many threads, hence the lock."""
    llm_calls: int = 0
    llm_cached: int = 0
    llm_failed: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    usd: float = 0.0
    search_calls: int = 0
    search_cached: int = 0
    search_failed: int = 0
    search_credits: int = 0
    fetches: int = 0
    fetch_cached: int = 0
    fetch_failed: int = 0
    retries: int = 0
    notes: list[str] = field(default_factory=list)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def add(self, **amounts: float) -> None:
        with self._lock:
            for name, amount in amounts.items():
                setattr(self, name, getattr(self, name) + amount)

    def note(self, msg: str) -> None:
        with self._lock:
            self.notes.append(msg[:300])

    def as_dict(self) -> dict[str, Any]:
        d = {k: v for k, v in self.__dict__.items() if not k.startswith("_")}
        d["usd"] = round(self.usd, 4)
        d["notes"] = self.notes[-25:]
        return d


class Guard:
    """Decides whether a new call may start: not after the time budget, not to a service that keeps failing."""

    def __init__(self, budget_s: float = 600, breaker_after: int = 12, clock: Callable[[], float] = time.monotonic):
        self.clock = clock
        self.deadline = clock() + budget_s
        self.breaker_after = breaker_after
        self.failures: dict[str, int] = {}
        self._lock = threading.Lock()

    def allows(self, service: str) -> bool:
        with self._lock:
            return self.clock() < self.deadline and self.failures.get(service, 0) < self.breaker_after

    def seconds_left(self) -> float:
        return max(0.0, self.deadline - self.clock())

    def record(self, service: str, ok: bool) -> bool:
        """Count consecutive failures. Returns True when this failure just opened the breaker."""
        with self._lock:
            self.failures[service] = 0 if ok else self.failures.get(service, 0) + 1
            return not ok and self.failures[service] == self.breaker_after


def retry_after(resp: httpx.Response) -> float | None:
    try:
        return float(resp.headers.get("retry-after", ""))
    except ValueError:
        return None


def post_json(http: httpx.Client, url: str, *, headers: dict[str, str], body: dict[str, Any], service: str,
              guard: Guard, usage: Usage, attempts: int = 5,
              sleep: Callable[[float], None] | None = None) -> dict[str, Any] | None:
    """POST and return the JSON body, retrying 429/5xx/network errors. None when it finally fails."""
    delay = 1.0
    for attempt in range(1, attempts + 1):
        if not guard.allows(service):
            return None
        try:
            resp = http.post(url, headers=headers, json=body)
            if resp.status_code == 200:
                guard.record(service, ok=True)
                return resp.json()
            if resp.status_code not in RETRYABLE:
                # 4xx other than 429 means our request is wrong; retrying would only repeat it.
                usage.note(f"{service} HTTP {resp.status_code}: {resp.text[:150]}")
                break
            wait = retry_after(resp) or delay
        except (httpx.TransportError, ValueError) as e:  # ValueError: a 200 whose body is not JSON
            wait = delay
            if attempt == attempts:
                usage.note(f"{service} {type(e).__name__}")
        if attempt < attempts:
            usage.add(retries=1)
            # Jitter spreads retries from many threads; never sleep past the run's time budget.
            (sleep or time.sleep)(min(30.0, wait, guard.seconds_left()) * (0.75 + random.random() / 2))
            delay = min(30.0, delay * 2)
    if guard.record(service, ok=False):
        usage.note(f"circuit open for {service}: fallbacks for the rest of the run")
    return None
