"""The CLI end to end on the shipped benchmark, offline with an empty cache: output must be complete and valid."""
from pathlib import Path

from resolvr.cli import main
from resolvr.records import KINDS, read_csv

DATA = Path(__file__).resolve().parents[1] / "benchmark" / "data"


def test_offline_run_on_benchmark_is_complete_and_valid(tmp_path):
    out = tmp_path / "out"
    rc = main(["match", "--db", str(DATA / "db"), "--input", str(DATA / "input"), "--out", str(out),
               "--cache", str(tmp_path / "c.sqlite"), "--offline"])
    assert rc == 0
    for kind in KINDS:
        inp = [r["id"] for r in read_csv(DATA / "input" / f"{kind}.csv")]
        db = {r["id"] for r in read_csv(DATA / "db" / f"{kind}.csv")}
        rows = read_csv(out / f"{kind}.csv")
        assert [r["id"] for r in rows] == inp
        assert all(r["match_id"] == "NEW" or r["match_id"] in db for r in rows)
        assert all(not r["dup_of"] or r["dup_of"] in inp for r in rows)
    assert main(["evaluate", "--gold", str(DATA / "gold"), "--pred", str(out)]) == 0
    assert (out / "metrics.json").exists()
