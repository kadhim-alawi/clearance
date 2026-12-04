import relate
import pytest

from clearance.engine import render_reason
from clearance.store import statement


def scenario(engine):
    for s, a in (("s1", "agent-1"), ("s2", "agent-2"), ("s3", "agent-3")):
        engine.register(s, a)
    engine.request("s1", "auth/token.py", "interface", "change refresh_token signature")
    engine.request("s3", "ui/login.tsx", "edit", "remember me")


def test_three_verdicts_with_paths(engine):
    scenario(engine)
    hold = engine.request("s2", "api/session.py")
    assert hold.verdict == "HOLD" and not hold.allowed
    first = hold.nearby[0]
    assert first["agent"] == "agent-1" and first["hops"] == 1
    assert first["path"] == ["api/session.py", "auth/token.py"]
    assert first["edges"][0]["why"] == ["import", "co-change"]
    adv = engine.request("s2", "api/routes.py")
    assert adv.verdict == "ADVISORY" and not adv.allowed
    assert adv.nearby[0]["path"] == ["api/routes.py", "ui/login.tsx"]
    assert adv.nearby[0]["edges"][0]["why"] == ["co-change"]
    assert adv.nearby[1]["hops"] == 2 and adv.nearby[1]["file"] == "auth/token.py"
    clear = engine.request("s2", "billing/invoice.py")
    assert clear.verdict == "CLEAR" and clear.allowed and clear.claim and clear.reason == ""


def test_same_file_is_held(engine):
    scenario(engine)
    d = engine.request("s2", "auth/token.py")
    assert d.verdict == "HOLD" and d.held_by["agent"] == "agent-1"
    assert "agent-1 holds auth/token.py itself" in d.reason


def test_advisory_read_back(engine):
    scenario(engine)
    first = engine.request("s2", "api/routes.py")
    second = engine.request("s2", "api/routes.py")
    assert not first.allowed and second.allowed and second.acknowledged and second.verdict == "ADVISORY"
    kinds = [e["kind"] for e in engine.snapshot()["events"] if e["file"] == "api/routes.py"]
    assert kinds == ["check", "acknowledged"]


def test_advisory_window_expires(engine):
    scenario(engine)
    engine.request("s2", "api/routes.py")
    engine.clock.advance(engine.settings.advisory_window_s + 5)
    again = engine.request("s2", "api/routes.py")
    assert again.verdict == "ADVISORY" and not again.allowed


def test_interface_mode_on_either_side_holds_one_hop(engine):
    for s in ("s1", "s2"):
        engine.register(s)
    engine.request("s1", "auth/token.py", "edit")
    assert engine.request("s2", "api/session.py", "edit").verdict == "ADVISORY"
    assert engine.request("s2", "api/session.py", "interface").verdict == "HOLD"


def test_double_grant_is_refused_by_the_constraint(engine):
    scenario(engine)
    grant = statement("grant")
    with pytest.raises(relate.IntegrityError):
        engine.dbt.call(lambda db: db.run(grant, {"session": "s2", "path": "auth/token.py", "claim": "c-x",
                                                  "mode": "edit", "intent": None, "now": "2026-12-07T14:05:00Z",
                                                  "ttl": 30}))


def test_release_and_expiry(engine):
    scenario(engine)
    engine.end_session("s1")
    d = engine.request("s2", "api/session.py")
    assert d.verdict == "ADVISORY"  # agent-3's login form is still two hops away
    engine.clock.advance(31 * 60)
    swept = engine.sweep()
    assert {r["file"] for r in swept} == {"ui/login.tsx"}  # an unacknowledged advisory grants nothing
    assert engine.dbt.call(lambda db: db.run("MATCH (c:Active) RETURN count(c) AS n"))[0]["n"] == 0


def test_renewal_keeps_one_claim(engine):
    engine.register("s1")
    a = engine.request("s1", "auth/token.py")
    b = engine.request("s1", "auth/token.py")
    assert b.renewed and b.claim == a.claim


def test_unindexed_file_is_cleared_and_flagged(engine):
    engine.register("s1")
    d = engine.request("s1", "new/feature.py")
    assert d.verdict == "CLEAR" and d.unindexed


def test_every_verdict_has_exactly_one_event_and_no_gaps(engine):
    scenario(engine)
    for p in ("api/session.py", "api/routes.py", "api/routes.py", "billing/tax.py"):
        engine.request("s2", p)
    rows = engine.dbt.call(lambda db: db.run(
        "MATCH (s:Session)-[:EMITTED]->(e:Event) RETURN s.id AS s, collect(e.seq) AS seqs"))
    for r in rows:
        assert sorted(r["seqs"]) == list(range(1, len(r["seqs"]) + 1))
    chained = engine.dbt.call(lambda db: db.run(
        "MATCH (s:Session {id: 's2'})-[:EMITTED]->(e:Event) WHERE NOT EXISTS { (e)-[:NEXT]->() } RETURN count(e) AS n"))
    assert chained[0]["n"] == 1  # one tail: the per-session chain is unbroken
    verdict_events = sum(1 for e in engine.snapshot()["events"] if e["verdict"])
    assert verdict_events == sum(engine.metrics()["counts"].values())


def test_holds_link_to_the_claim_that_caused_them(engine):
    scenario(engine)
    engine.request("s2", "api/session.py")
    why = engine.why_held("s2")
    assert why == [{"seq": 2, "file": "api/session.py", "blocker": "agent-1",
                    "their_intent": "change refresh_token signature"}]


def test_evidence_paths_re_verify(engine):
    """Every stored HOLD or ADVISORY path is a real chain of COUPLED edges in the graph."""
    scenario(engine)
    for p in ("api/session.py", "api/routes.py", "tests/test_session.py"):
        engine.request("s2", p)
    events = [e for e in engine.snapshot()["events"] if e["verdict"] in ("HOLD", "ADVISORY")]
    assert events
    for e in events:
        for n in e["evidence"]["nearby"]:
            for a, b in zip(n["path"], n["path"][1:]):
                ok = engine.dbt.call(lambda db: db.run(
                    "MATCH (a:File {path: $a})-[:COUPLED]-(b:File {path: $b}) RETURN count(*) AS n", {"a": a, "b": b}))
                assert ok[0]["n"] >= 1, (a, b)


def test_traffic_includes_flight_plan_targets(engine):
    scenario(engine)
    plan = engine.flight_plan("s2", "Add sliding renewal to the session store")
    assert plan["targets"][0]["target"] == "api/session.py"
    traffic = engine.traffic("s2")
    assert traffic[0]["agent"] == "agent-1" and traffic[0]["hops"] == 1


def test_reason_text_is_short_and_names_the_path(engine):
    scenario(engine)
    d = engine.request("s2", "api/session.py")
    assert d.reason.splitlines()[0] == "HOLD api/session.py"
    assert "api/session.py imports auth/token.py" in d.reason
    assert len(d.reason.split()) < 120
    assert render_reason({"verdict": "CLEAR", "path": "x"}) == ""


def test_one_active_claim_per_file_under_concurrent_requests(engine):
    import random
    import threading
    files = ["auth/token.py", "api/session.py", "api/routes.py", "ui/login.tsx", "billing/tax.py", "billing/invoice.py"]
    sessions = [f"s{i}" for i in range(8)]
    errors = []

    def worker(sid, seed):
        rng = random.Random(seed)
        try:
            for _ in range(60):
                p = rng.choice(files)
                if rng.random() < 0.15:
                    engine.release(sid)
                else:
                    engine.request(sid, p, rng.choice(["edit", "interface"]))
        except Exception as e:  # pragma: no cover
            errors.append(e)

    threads = [threading.Thread(target=worker, args=(s, i)) for i, s in enumerate(sessions)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors
    dup = engine.dbt.call(lambda db: db.run(
        "MATCH (c:Active) WITH c.file AS f, count(*) AS n WHERE n > 1 RETURN f"))
    assert dup == []
