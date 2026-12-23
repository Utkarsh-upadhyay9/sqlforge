import sqlite3
import time

import pytest

from pipeline.sandbox import run


@pytest.fixture
def db(tmp_path):
    path = tmp_path / "t.sqlite"
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE t (a INTEGER, b TEXT)")
    con.executemany("INSERT INTO t VALUES (?, ?)", [(i, f"row {i}") for i in range(3000)])
    con.commit()
    con.close()
    return path


def test_select_and_cte(db):
    assert run(db, "SELECT count(*) FROM t").rows == [(3000,)]
    assert run(db, "WITH x AS (SELECT a FROM t WHERE a < 2) SELECT * FROM x;").rows == [(0,), (1,)]


def test_rows_are_capped(db):
    r = run(db, "SELECT * FROM t")
    assert len(r.rows) == 1000 and r.truncated


@pytest.mark.parametrize("sql", [
    "", "-- nothing", "not sql", "SELECT nope FROM t",
    "DELETE FROM t", "DROP TABLE t", "INSERT INTO t VALUES (1, 'x')", "UPDATE t SET a = 0",
    "WITH x AS (SELECT 1) DELETE FROM t",
    "CREATE TABLE u (a)", "CREATE TEMP TABLE u (a)", "VACUUM", "VACUUM INTO '/tmp/sqlforge-leak'",
    "ATTACH '/etc/passwd' AS p", "PRAGMA writable_schema=1", "PRAGMA hard_heap_limit=0",
    "SELECT * FROM pragma_table_info('t')", "SELECT load_extension('x')", "SELECT readfile('/etc/passwd')",
    "SELECT 1; DROP TABLE t", "SELECT 1; SELECT 2", "BEGIN", "SELECT ?", "SELECT 1\x00",
])
def test_rejected(db, sql):
    before = db.read_bytes()
    assert run(db, sql).error
    assert db.read_bytes() == before


@pytest.mark.parametrize("sql", [
    "WITH RECURSIVE r(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM r) SELECT count(*) FROM r",
    "WITH RECURSIVE r(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM r) SELECT n FROM r ORDER BY n DESC",
    "SELECT count(*) FROM t a, t b, t c, t d",
    "SELECT a.b || b.b || c.b FROM t a, t b, t c ORDER BY 1",
    "SELECT hex(randomblob(900000000))",
    "SELECT group_concat(hex(zeroblob(400000))) FROM t",
    "SELECT count(*) FROM t WHERE replace(hex(zeroblob(400000)), '0', 'ab') LIKE '%a%b%a%c%d%'",
    "SELECT sum(instr(hex(zeroblob(49999)), substr(hex(zeroblob(49999)), 1, 40000) || a)) FROM t",
    "SELECT count(*) FROM (SELECT DISTINCT randomblob(90000) FROM t a, t b)",
])
def test_resource_exhaustion_is_stopped(db, sql):
    start = time.monotonic()
    assert run(db, sql, timeout_s=1).error
    assert time.monotonic() - start < 3
