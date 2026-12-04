"""Command line: `resolvr match` and `resolvr evaluate`."""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

from .cache import Cache
from .evaluate import evaluate, to_markdown
from .pipeline import resolve
from .records import KINDS, load, write_output
from .services import DEFAULT_MODEL, build_services


def cmd_match(a: argparse.Namespace) -> int:
    t0 = time.monotonic()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    cache = Cache(a.cache)
    svc, http = build_services(cache, model=a.model, offline=a.offline, budget_s=a.budget)
    keys = {"OPENROUTER_API_KEY": bool(os.environ.get("OPENROUTER_API_KEY")),
            "SERPER_API_KEY": bool(os.environ.get("SERPER_API_KEY"))}
    mode = "offline (cache only)" if a.offline or not all(keys.values()) else "online"
    print(f"resolvr: {mode}, model {a.model}, cache {a.cache}")
    if not a.offline:
        for name, present in keys.items():
            if not present:
                print(f"  {name} is not set: that service answers from the cache only", file=sys.stderr)
    try:
        for kind in a.kinds:
            db, recs = load(a.db, a.input, kind)
            recs = recs[: a.limit] if a.limit else recs
            resolve(db, recs, svc, log=lambda m: print("  " + m))
            write_output(out / f"{kind}.csv", kind, recs)
            with open(out / f"{kind}.decisions.jsonl", "w", encoding="utf-8") as fh:
                for r in recs:  # why each row was decided, for debugging and review
                    fh.write(json.dumps({"id": r.id, "name": r.name, "match_id": r.match_id, "dup_of": r.dup_of,
                                         "confidence": round(r.confidence, 3), "reason": r.reason,
                                         "candidates": [c["id"] for c in r.candidates], "link_hits": r.link_hits,
                                         "links": r.links}, ensure_ascii=False) + "\n")
    finally:
        http.close()
        cache.close()
    stats = svc.usage.as_dict() | {"seconds": round(time.monotonic() - t0, 1), "model": a.model, "mode": mode}
    (out / "stats.json").write_text(json.dumps(stats, indent=2) + "\n")
    print(f"done in {stats['seconds']} s: ${stats['usd']:.4f} OpenRouter ({stats['llm_calls']} calls, "
          f"{stats['llm_cached']} cached), {stats['search_credits']} Serper queries ({stats['search_cached']} cached), "
          f"{stats['retries']} retries -> {out}")
    return 0


def cmd_evaluate(a: argparse.Namespace) -> int:
    res = evaluate(a.gold, a.pred)
    md = to_markdown(res)
    print(md)
    (Path(a.pred) / "metrics.json").write_text(json.dumps(res, indent=2) + "\n")
    (Path(a.pred) / "metrics.md").write_text(md)
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="resolvr", description="Entity resolution with an LLM and web search.")
    sub = ap.add_subparsers(dest="command", required=True)

    m = sub.add_parser("match", help="resolve input records against a database")
    m.add_argument("--db", required=True, help="folder with <kind>.csv: id,name,description,links...")
    m.add_argument("--input", required=True, help="folder with <kind>.csv: id,name,text")
    m.add_argument("--out", required=True, help="output folder")
    m.add_argument("--cache", default=".resolvr/cache.sqlite", help="sqlite cache of every call")
    m.add_argument("--model", default=os.environ.get("RESOLVR_MODEL", DEFAULT_MODEL), help="OpenRouter model id")
    m.add_argument("--offline", action="store_true", help="no network: cache plus deterministic rules")
    m.add_argument("--kinds", nargs="+", default=KINDS, choices=KINDS)
    m.add_argument("--limit", type=int, default=0, help="only the first N input rows per kind (cheap trials)")
    m.add_argument("--budget", type=float, default=600, help="seconds after which no new calls start")
    m.set_defaults(fn=cmd_match)

    e = sub.add_parser("evaluate", help="score an output folder against gold labels")
    e.add_argument("--gold", required=True, help="folder with gold <kind>.csv")
    e.add_argument("--pred", required=True, help="output folder of `resolvr match`")
    e.set_defaults(fn=cmd_evaluate)

    a = ap.parse_args(argv)
    return int(a.fn(a))


if __name__ == "__main__":
    sys.exit(main())
