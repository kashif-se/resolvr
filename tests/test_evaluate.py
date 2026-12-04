import csv

from resolvr.evaluate import evaluate, to_markdown

GOLD = [
    {"id": "a", "match_id": "o1", "dup_of": "", "domain": "", "linkedin": "", "crunchbase": "", "x": "", "trap": "t1"},
    {"id": "b", "match_id": "NEW", "dup_of": "", "domain": "b.com|b.io", "linkedin": "", "crunchbase": "",
     "x": "https://x.com/b", "trap": "t2"},
    {"id": "c", "match_id": "NEW", "dup_of": "b", "domain": "b.com|b.io", "linkedin": "", "crunchbase": "",
     "x": "https://x.com/b", "trap": "t2"},
    {"id": "d", "match_id": "o2", "dup_of": "", "domain": "", "linkedin": "", "crunchbase": "", "x": "", "trap": "t1"},
]
PRED = [
    {"id": "a", "match_id": "o1", "dup_of": "", "domain": "", "linkedin": "", "crunchbase": "", "x": ""},
    {"id": "b", "match_id": "NEW", "dup_of": "", "domain": "b.io", "linkedin": "https://www.linkedin.com/company/q",
     "crunchbase": "", "x": "https://x.com/wrong"},
    {"id": "c", "match_id": "NEW", "dup_of": "b", "domain": "b.io", "linkedin": "", "crunchbase": "", "x": ""},
    {"id": "d", "match_id": "NEW", "dup_of": "", "domain": "", "linkedin": "", "crunchbase": "", "x": ""},
]


def write(path, rows):
    with open(path, "w", newline="") as fh:
        w = csv.DictWriter(fh, list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def test_metrics(tmp_path):
    (tmp_path / "g").mkdir()
    (tmp_path / "p").mkdir()
    write(tmp_path / "g" / "organizations.csv", GOLD)
    write(tmp_path / "p" / "organizations.csv", PRED)
    m = evaluate(tmp_path / "g", tmp_path / "p")["organizations"]
    assert m["decision_accuracy"] == 0.75
    assert m["match_precision"] == 1.0 and m["match_recall"] == 0.5
    assert m["links"]["domain"] == {"filled": 2, "verifiable": 2, "correct": 2, "gold_known": 2,
                                    "precision": 1.0, "coverage": 1.0}
    assert m["links"]["x"]["precision"] == 0.0
    assert m["links"]["linkedin"]["verifiable"] == 0  # gold unknown: not scored either way
    assert m["dedupe"]["f1"] == 1.0
    assert m["by_trap"]["t1"]["correct"] == 1
    assert "Decision accuracy" in to_markdown({"organizations": m})
