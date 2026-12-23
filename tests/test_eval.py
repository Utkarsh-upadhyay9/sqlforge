import json

import numpy as np
import pytest

from eval.data import CUSTOM_DRAFT, DATA
from eval.report import bootstrap
from eval.run import is_ordered, matches
from pipeline.sandbox import Result, connect, run
from router.model import Router
from router.train import choose, fit


def result(*rows, **kw):
    return Result(columns=["c"] * len(rows[0]) if rows else ["c"], rows=list(rows), **kw)


def test_matches():
    assert matches(result((1, "a"), (2, "b")), result((2.0, "b"), (1, "a")), ordered=False)
    assert not matches(result((1, "a"), (2, "b")), result((2, "b"), (1, "a")), ordered=True)
    assert not matches(result((1,), (1,)), result((1,)), ordered=False)
    assert matches(result((0.1 + 0.2,)), result((0.3,)), ordered=True)
    assert not matches(result(("1",)), result((1,)), ordered=False)
    assert not matches(Result(columns=["a", "b"]), Result(columns=["a"]), ordered=False)
    assert not matches(result((1,), error="x"), result((1,)), ordered=False)


@pytest.mark.parametrize("sql,expected", [
    ("SELECT a FROM t ORDER  BY a", True),
    ("SELECT a FROM (SELECT a FROM t ORDER BY a LIMIT 3)", False),
    ("SELECT RANK() OVER (ORDER BY f(a)) FROM t", False),
    ("SELECT ' order by ( ' FROM t", False),
    ("SELECT a FROM t WHERE a IN (SELECT b FROM u) ORDER BY a", True),
])
def test_is_ordered(sql, expected):
    assert is_ordered(sql) is expected


def test_bootstrap_brackets_the_mean():
    low, high = bootstrap(np.array([1.0] * 70 + [0.0] * 30))
    assert 0.58 < low < 0.7 < high < 0.82


def test_custom_draft_is_answerable_and_unambiguous():
    draft = [json.loads(line) for line in CUSTOM_DRAFT.read_text().splitlines()]
    assert len(draft) == len({q["question"] for q in draft}) == len({q["id"] for q in draft}) == 300
    for q in draft:
        db = DATA / f"{q['db']}.sqlite"
        r = run(db, q["sql"])
        assert r.error is None and r.rows and r.rows != [(None,)], q["id"]
        # A query whose answer depends on tie-breaking changes when SQLite scans backwards.
        con = connect(db)
        con.execute("PRAGMA reverse_unordered_selects=ON")
        assert matches(result_of(con, q["sql"]), r, is_ordered(q["sql"])), q["id"]


def result_of(con, sql):
    cur = con.execute(sql)
    return Result(columns=[d[0] for d in cur.description], rows=cur.fetchall())


def test_router_learns_and_survives_saving(tmp_path):
    rng = np.random.default_rng(0)
    cheap, full, sizes = [], [], []
    for i in range(400):
        hard = rng.random() < 0.5
        words = "join every supplier with each customer order and rank them" if hard else "how many singers are there"
        cheap.append({"question": f"{words} {i}", "db_id": f"db{i % 20}", "correct": bool(not hard or rng.random() < 0.2), "cost": 0.001})
        full.append({"correct": bool(rng.random() < 0.95), "agreement": 0.6 if hard else 1.0, "cost": 0.08})
        sizes.append([len(cheap[-1]["question"].split()), 5, 25])
    router, points = fit(cheap, full, np.array(sizes, dtype=float))
    best, always = choose(points), points[0]
    assert always["full_share"] == 1 and points[-1]["full_share"] == 0
    assert best["accuracy"] >= always["accuracy"] - 0.01 and best["cost"] < 0.7 * always["cost"]

    router.save(tmp_path / "r.npz")
    loaded = Router.load(tmp_path / "r.npz")
    db = DATA / "library.sqlite"
    assert loaded.needs_full("join every supplier with each customer order and rank them all", db)
    assert not loaded.needs_full("how many singers are there now", db)
    assert Router.load(tmp_path / "missing.npz") is None
