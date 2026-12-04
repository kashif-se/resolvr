"""A small sqlite key-value cache for every LLM answer, search result and page fetch.

Keys are a hash of the exact request, so a changed prompt or query is a new key and an unchanged one is
free on the next run. Values never contain API keys: only the parsed response is stored.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any


class Cache:
    def __init__(self, path: str | Path):
        path = Path(path)
        if str(path) != ":memory:":
            path.parent.mkdir(parents=True, exist_ok=True)
        # One connection shared by the worker threads, guarded by a lock: simple and fast enough here.
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._lock = threading.Lock()
        with self._lock:
            self._db.execute("CREATE TABLE IF NOT EXISTS cache (k TEXT PRIMARY KEY, kind TEXT, v TEXT, ts REAL)")
            self._db.commit()

    @staticmethod
    def key(kind: str, request: Any) -> str:
        blob = json.dumps(request, sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(f"{kind}\n{blob}".encode()).hexdigest()

    def get(self, key: str) -> Any | None:
        with self._lock:
            row = self._db.execute("SELECT v FROM cache WHERE k = ?", (key,)).fetchone()
        return json.loads(row[0]) if row else None

    def put(self, key: str, kind: str, value: Any) -> None:
        with self._lock:
            self._db.execute("INSERT OR REPLACE INTO cache VALUES (?, ?, ?, ?)",
                             (key, kind, json.dumps(value, ensure_ascii=False), time.time()))
            self._db.commit()

    def close(self) -> None:
        with self._lock:
            self._db.close()
