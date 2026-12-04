"""Core matching logic and the whole pipeline against fake services."""
from conftest import FakeFetch, FakeLLM, FakeSearch, hit, org

from resolvr.dedupe import dedupe, similar_names
from resolvr.enrich import enrich
from resolvr.match import MATCH_MIN_CONF, decide, fallback_match, query_name, shortlist
from resolvr.pipeline import make_pmap, resolve
from resolvr.records import Database, Record
from resolvr.retrieve import Retriever
from resolvr.services import Services


def test_link_hit_brings_a_renamed_record_into_the_candidates(org_db):
    # The incoming name shares nothing with "Northwind Capital", but its website shows up in the results.
    rec = org("i1", "Blue Harbour Partners", "Investment firm")
    rec.evidence = [hit("https://www.northwind.vc/team")]
    shortlist(org_db, Retriever(org_db), rec)
    assert rec.link_hits == ["o2"]
    assert rec.candidates[0]["id"] == "o2" and rec.candidates[0]["link_hit"]


def test_low_confidence_match_becomes_new(org_db):
    class Unsure(FakeLLM):
        def complete_json(self, system, user, *, max_tokens=300):
            return {"match_id": "o1", "confidence": MATCH_MIN_CONF - 0.1, "reason": "maybe"}

    rec = org("i1", "Acme Robotics")
    shortlist(org_db, Retriever(org_db), rec)
    decide(org_db, rec, Unsure())
    assert rec.match_id == "NEW"


def test_llm_answer_outside_the_candidates_falls_back_to_rules(org_db):
    class Hallucinates(FakeLLM):
        def complete_json(self, system, user, *, max_tokens=300):
            return {"match_id": "o999", "confidence": 1.0}

    rec = org("i1", "ACME ROBOTICS GmbH")
    shortlist(org_db, Retriever(org_db), rec)
    decide(org_db, rec, Hallucinates())
    assert rec.match_id == "o1" and rec.reason.startswith("rule")


def test_fallback_rules_are_conservative(org_db):
    rec = org("i1", "Acme Robot")  # close, but not the same name key
    shortlist(org_db, Retriever(org_db), rec)
    assert fallback_match(org_db, rec)[0] == "NEW"


def test_enrich_only_keeps_seen_links_and_never_a_db_records_link(org_db):
    class Greedy(FakeLLM):
        def complete_json(self, system, user, *, max_tokens=300):
            return {"domain": "invented.com", "linkedin": "https://www.linkedin.com/company/acme-robotics",
                    "x": "https://x.com/zephyr", "confidence": {"domain": 1, "linkedin": 1, "x": 0.9}}

    search = FakeSearch({"Zephyr": [hit("https://www.linkedin.com/company/acme-robotics"),
                                    hit("https://twitter.com/zephyr")]})
    rec = org("i1", "Zephyr", "Drone startup")
    enrich(rec, org_db, Services(Greedy(), search, FakeFetch()))
    # invented.com was never seen; the LinkedIn page belongs to DB record o1; only X survives.
    assert rec.links == {"x": "https://x.com/zephyr"}


def test_homepage_social_links_are_offered(org_db):
    search = FakeSearch({"Zephyr": [hit("https://zephyr.io/")]})
    fetch = FakeFetch({"https://zephyr.io": {"final_url": "https://zephyr.io/",
                                             "social": ["https://www.linkedin.com/company/zephyr-drones"]}})
    rec = org("i1", "Zephyr", "Drone startup")
    enrich(rec, org_db, Services(FakeLLM(), search, fetch))
    assert rec.links["domain"] == "zephyr.io"
    assert rec.links["linkedin"] == "https://www.linkedin.com/company/zephyr-drones"


def test_dedupe_groups_and_shares_links():
    a, b, c = org("i1", "Zephyr Drones"), org("i2", "ZEPHYR DRONES Ltd"), org("i3", "Quasar Labs")
    a.links, a.link_conf = {"domain": "zephyr.io"}, {"domain": 0.9}
    b.links, b.link_conf = {"domain": "zephyr-drones.com"}, {"domain": 0.7}
    groups = dedupe([a, b, c], FakeLLM(), make_pmap(2))
    assert groups == 1 and b.dup_of == "i1" and not a.dup_of and not c.dup_of
    assert b.links["domain"] == "zephyr.io"  # the more confident link wins for the whole group


def test_similar_people_names():
    p = lambda n: Record("x", n, "", "people")  # noqa: E731
    assert similar_names(p("Bill Gates"), p("William Gates"))
    assert similar_names(p("W. Gates"), p("William Gates"))
    assert not similar_names(p("Bill Gates"), p("Bill Gross"))


def test_query_name_drops_legal_forms_and_dots():
    assert query_name("Oatly AB") == "Oatly"
    assert query_name("Tyres.co.uk") == "Tyres co uk"
    assert query_name("acme.io") == "acme"


def test_whole_pipeline_survives_failing_calls(org_db):
    recs = [org("i1", "Acme Robotics", "robots"), org("i2", "Globex Holdings", "Broken"),
            org("i3", "Zephyr", "drones"), org("i4", "zephyr", "drones again")]
    llm = FakeLLM(broken=("Broken",))
    svc = Services(llm, FakeSearch({"Zephyr": [hit("https://zephyr.io")]}), FakeFetch())
    out = resolve(org_db, recs, svc, workers=4, log=lambda m: None)
    by_id = {r.id: r for r in out}
    assert by_id["i1"].match_id == "o1"
    assert by_id["i2"].match_id == "o3" and by_id["i2"].reason.startswith("rule")  # LLM failed: rules decided
    assert by_id["i4"].dup_of == "i3"
    assert llm.calls > 0


def test_offline_everything_none_still_gives_complete_output(org_db):
    class Dead:
        def complete_json(self, *a, **k):
            return None

        def search(self, q):
            return None

        def page(self, u):
            return None

    recs = [org("i1", "Acme Robotics"), org("i2", "Something New")]
    resolve(org_db, recs, Services(Dead(), Dead(), Dead()), log=lambda m: None)
    assert [r.match_id for r in recs] == ["o1", "NEW"]


def test_database_indexes_links():
    db = Database([{"id": "p1", "name": "Jane Doe", "description": "", "linkedin": "https://linkedin.com/in/jd/",
                    "crunchbase": "", "x": "https://twitter.com/jd"}], "people")
    assert db.owner_of("https://www.linkedin.com/in/jd") == "p1"
    assert db.owner_of("https://x.com/JD") == "p1"
