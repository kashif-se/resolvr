"""Score an output folder against a gold folder.

Metrics per entity kind:
  decision accuracy   match_id exactly right (an existing id, or NEW), over all rows
  match precision     of the rows we matched to the DB, how many went to the right record
  match recall        of the rows that are in the DB, how many we matched to the right record
  NEW accuracy        the binary call "new vs already known" is right
  link precision      per field, among links we filled on truly-new rows whose gold value is known
  link coverage       per field, correct links / truly-new rows that have a gold value
  dedupe P / R / F1   over pairs of rows that are the same new entity
"""
from __future__ import annotations

import json
from collections import defaultdict
from itertools import combinations
from pathlib import Path
from typing import Any

from .normalize import link_fields, link_id
from .records import KINDS, read_csv


def ratio(a: int, b: int) -> float | None:
    return a / b if b else None


def pairs(clusters: dict[str, str]) -> set[tuple[str, str]]:
    """All unordered row pairs that share a cluster id."""
    members: dict[str, list[str]] = defaultdict(list)
    for row_id, cluster in clusters.items():
        members[cluster].append(row_id)
    return {tuple(sorted(p)) for ids in members.values() for p in combinations(ids, 2)}  # type: ignore[misc]


def score_kind(gold_rows: list[dict[str, str]], pred_rows: list[dict[str, str]], kind: str) -> dict[str, Any]:
    pred = {r["id"]: r for r in pred_rows}
    missing = [g["id"] for g in gold_rows if g["id"] not in pred]
    if missing:
        raise ValueError(f"{kind}: {len(missing)} rows missing from the output, e.g. {missing[:3]}")

    right = sum(pred[g["id"]]["match_id"] == g["match_id"] for g in gold_rows)
    pred_matched = [g for g in gold_rows if pred[g["id"]]["match_id"] != "NEW"]
    gold_matched = [g for g in gold_rows if g["match_id"] != "NEW"]
    new_right = sum((pred[g["id"]]["match_id"] == "NEW") == (g["match_id"] == "NEW") for g in gold_rows)

    links: dict[str, dict[str, Any]] = {}
    for f in link_fields(kind):
        filled = verifiable = correct = known = 0
        for g in gold_rows:
            if g["match_id"] != "NEW":
                continue
            accepted = {link_id(v) for v in g.get(f, "").split("|") if v}
            known += bool(accepted)
            p = pred[g["id"]]
            if p["match_id"] != "NEW" or not p.get(f):
                continue
            filled += 1
            if accepted:  # Wikidata lacking a value does not prove the link wrong, so it is not scored
                verifiable += 1
                correct += link_id(p[f]) in accepted
        links[f] = {"filled": filled, "verifiable": verifiable, "correct": correct, "gold_known": known,
                    "precision": ratio(correct, verifiable), "coverage": ratio(correct, known)}

    gold_pairs = pairs({g["id"]: g["dup_of"] or g["id"] for g in gold_rows if g["match_id"] == "NEW"})
    pred_pairs = pairs({i: p["dup_of"] or i for i, p in pred.items() if p["match_id"] == "NEW"})
    hit = len(gold_pairs & pred_pairs)
    p_, r_ = ratio(hit, len(pred_pairs)), ratio(hit, len(gold_pairs))
    f1 = 2 * p_ * r_ / (p_ + r_) if p_ and r_ else 0.0

    by_trap: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for g in gold_rows:
        t = by_trap[g.get("trap") or "all"]
        t[0] += pred[g["id"]]["match_id"] == g["match_id"]
        t[1] += 1

    total_correct = sum(v["correct"] for v in links.values())
    total_verifiable = sum(v["verifiable"] for v in links.values())
    return {
        "rows": len(gold_rows),
        "decision_accuracy": ratio(right, len(gold_rows)),
        "match_precision": ratio(sum(pred[g["id"]]["match_id"] == g["match_id"] for g in pred_matched),
                                 len(pred_matched)),
        "match_recall": ratio(sum(pred[g["id"]]["match_id"] == g["match_id"] for g in gold_matched),
                              len(gold_matched)),
        "new_accuracy": ratio(new_right, len(gold_rows)),
        "links": links,
        "link_precision": ratio(total_correct, total_verifiable),
        "dedupe": {"gold_pairs": len(gold_pairs), "pred_pairs": len(pred_pairs), "correct_pairs": hit,
                   "precision": p_, "recall": r_, "f1": f1},
        "by_trap": {t: {"correct": c, "rows": n, "accuracy": c / n} for t, (c, n) in sorted(by_trap.items())},
    }


def evaluate(gold_dir: str | Path, pred_dir: str | Path) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for kind in KINDS:
        g, p = Path(gold_dir) / f"{kind}.csv", Path(pred_dir) / f"{kind}.csv"
        if g.exists() and p.exists():
            out[kind] = score_kind(read_csv(g), read_csv(p), kind)
    stats = Path(pred_dir) / "stats.json"
    if stats.exists():
        out["run"] = json.loads(stats.read_text())
    return out


def pct(v: float | None) -> str:
    return "n/a" if v is None else f"{100 * v:.1f}%"


def to_markdown(res: dict[str, Any]) -> str:
    kinds = [k for k in KINDS if k in res]
    head = "| Metric | " + " | ".join(kinds) + " |\n|---|" + "---:|" * len(kinds) + "\n"
    rows = [("Decision accuracy", lambda m: pct(m["decision_accuracy"])),
            ("Match precision", lambda m: pct(m["match_precision"])),
            ("Match recall", lambda m: pct(m["match_recall"])),
            ("NEW-vs-existing accuracy", lambda m: pct(m["new_accuracy"])),
            ("Link precision (all fields)", lambda m: pct(m["link_precision"])),
            *[(f"Link precision: {f}", lambda m, f=f: (
                f"{pct(m['links'][f]['precision'])} ({m['links'][f]['correct']}/{m['links'][f]['verifiable']})"
                if f in m["links"] else "")) for f in ("domain", "linkedin", "crunchbase", "x")],
            *[(f"Link coverage: {f}", lambda m, f=f: pct(m["links"][f]["coverage"]) if f in m["links"] else "")
              for f in ("domain", "linkedin", "crunchbase", "x")],
            ("Dedupe pairwise F1", lambda m: f"{pct(m['dedupe']['f1'])} "
                                             f"(P {pct(m['dedupe']['precision'])}, R {pct(m['dedupe']['recall'])})")]
    body = "".join(f"| {name} | " + " | ".join(fn(res[k]) for k in kinds) + " |\n" for name, fn in rows)
    traps = sorted({t for k in kinds for t in res[k]["by_trap"]})
    trap_table = "\n| Trap | " + " | ".join(kinds) + " |\n|---|" + "---:|" * len(kinds) + "\n" + "".join(
        f"| `{t}` | " + " | ".join(
            (f"{res[k]['by_trap'][t]['correct']}/{res[k]['by_trap'][t]['rows']}" if t in res[k]["by_trap"] else "")
            for k in kinds) + " |\n" for t in traps)
    run = res.get("run")
    cost = ""
    if run:
        cost = (f"\nRun: {run['mode']}, model `{run['model']}`, {run['seconds']} s, "
                f"${run['usd']:.4f} OpenRouter ({run['llm_calls']} LLM calls, {run['llm_cached']} cached), "
                f"{run['search_credits']} Serper queries ({run['search_cached']} cached), "
                f"{run['fetches']} page fetches, {run['retries']} retries.\n")
    return head + body + trap_table + cost
