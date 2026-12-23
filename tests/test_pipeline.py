import itertools
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from pipeline import sandbox, schema
from pipeline.core import CHEAP, FULL, Candidate, Config, answer, extract_sql, solve, solve_all, vote
from pipeline.llm import SMALL, STRONG, BudgetExceeded, Call, Reply, price

DB = Path(__file__).parent.parent / "data" / "harbor.sqlite"
GOOD, OTHER = "SELECT count(*) FROM emp", "SELECT count(*) FROM store"


def block(sql):
    return f"```sql\n{sql};\n```"


def test_extract_sql():
    assert extract_sql("First\n```sql\nSELECT 1;\n```\nor\n```\nSELECT 2\n```") == "SELECT 2"
    assert extract_sql(" SELECT 3; ") == "SELECT 3"


def test_majority_wins_even_with_different_sql(make_llm):
    llm = make_llm([block(s) for s in (OTHER, GOOD, "SELECT 21.0", OTHER, "SELECT count(id) FROM emp")])
    a = solve("How many employees?", DB, FULL, llm)
    assert a.result.rows == [(21,)] and a.agreement == 3 / 5
    assert a.cost == pytest.approx(5 * price(STRONG, 1000, 100))


@pytest.mark.parametrize("size", [1, 2, 3, 5])
def test_stopping_early_never_changes_the_winner(size):
    """Every possible set of replies, against a vote over all of them."""
    sqls = ["SELECT 1", "SELECT 2", "SELECT 1.0", "SELECT nope"]
    cases = list(itertools.product(sqls, repeat=size))

    def reply(call):
        case, draft = map(int, call.sample.split("."))
        return Reply(cases[case][draft], 0.01, 1.0)

    llm = NS(complete=lambda calls: [reply(c) for c in calls])
    answers = solve_all([answer("?", DB, Config(STRONG, size), run) for run in range(len(cases))], llm)
    results = {s: sandbox.run(DB, s) for s in sqls}
    majority = size // 2 + 1
    for case, a in zip(cases, answers):
        everyone = [Candidate(s, results[s]) for s in case]
        assert a.sql == vote(everyone).sql
        settled = vote(everyone[:majority]).votes == majority
        assert len(a.candidates) == (majority if settled else size)
        assert a.cost == pytest.approx(0.01 * len(a.candidates))


def test_a_shared_mistake_is_repaired_once_and_never_counts_as_agreement(make_llm):
    llm = make_llm(lambda params: block("SELECT nope FROM emp"))
    a = solve("How many employees?", DB, FULL, llm)
    assert a.result.error and a.agreement == 0 and len(a.candidates) == 5
    assert len(llm.client.requests) == 6  # three drafts, their one repair, two more drafts


def test_each_broken_query_is_repaired_once(make_llm):
    llm = make_llm([block(s) for s in ("SELECT nope FROM emp", "SELECT nope FROM emp", OTHER, GOOD, "DROP TABLE emp", GOOD, "SELECT 1 +")])
    a = solve("How many employees?", DB, FULL, llm)
    assert a.sql == GOOD and a.agreement == 3 / 5
    assert len(llm.client.requests) == 7
    assert "no such column: nope" in llm.client.requests[3]["messages"][0]["content"]


def test_all_candidates_failing_is_reported(make_llm):
    a = solve("?", DB, CHEAP, make_llm(["I cannot answer that."]))
    assert a.result.error and a.agreement == 0


def test_ablations_and_reruns_reuse_cached_calls(make_llm):
    llm = make_llm(lambda params: block(GOOD))
    solve("q one", DB, FULL, llm)
    spent = llm.spent()
    solve("q one", DB, Config(STRONG, 3, retrieval=True, repair=True), llm)
    assert len(llm.client.requests) == 3 and llm.spent() == spent > 0
    solve("q one", DB, FULL, llm, run=1)
    assert len(llm.client.requests) == 6


def test_batch_matches_live_at_half_price(make_llm):
    def script(params):
        text = params["messages"][0]["content"]
        return block(GOOD if "employees" in text else OTHER)

    live, batch = make_llm(script), make_llm(script, batch=True)
    questions = ["How many employees?", "How many stores?"]
    a, b = (solve_all([answer(q, DB, FULL) for q in questions], llm) for llm in (live, batch))
    assert [x.sql for x in a] == [x.sql for x in b] == [GOOD, OTHER]
    assert a[0].cost == b[0].cost and b[0].seconds is None and a[0].seconds is not None
    assert batch.spent() == pytest.approx(live.spent() / 2)


def test_paid_batches_survive_a_crash(make_llm, monkeypatch):
    llm = make_llm(lambda p: block(GOOD), batch=True)
    call = Call(SMALL, "x")
    collect = llm._collect_batches
    monkeypatch.setattr(llm, "_collect_batches", lambda: None)
    with pytest.raises(RuntimeError):
        llm.complete([call])
    monkeypatch.setattr(llm, "_collect_batches", collect)
    assert "emp" in llm.complete([call])[0].text
    assert len(llm.client.requests) == 1


def test_spend_cap(make_llm):
    llm = make_llm(lambda p: "x", cap=price(STRONG, 1000, 100) * 1.5)
    llm.complete([Call(STRONG, "a")])
    llm.complete([Call(STRONG, "b")])
    with pytest.raises(BudgetExceeded):
        llm.complete([Call(STRONG, "c")])
    llm.complete([Call(STRONG, "a")])  # cached answers stay free
    with pytest.raises(BudgetExceeded):
        make_llm(lambda p: "x", cap=0.001, batch=True).complete([Call(STRONG, "a")])


def test_long_prompts_cost_more_on_the_small_model():
    assert price(SMALL, 200_000, 0) == pytest.approx(0.10)
    assert price(SMALL, 100_000, 0) == pytest.approx(0.01)


def test_retrieval_keeps_bridge_tables_and_points_out_values():
    question = "Which suppliers in Germany provide products tagged heavy-duty?"
    kept = schema.retrieve(question, DB)
    assert {"supp", "prod_supp", "prod_tag", "tag"} <= kept.keys()
    text = schema.render(DB, kept, question)
    assert "question mentions 'Germany'" in text and "question mentions 'heavy-duty'" in text
    assert len(text) < len(schema.render(DB))
