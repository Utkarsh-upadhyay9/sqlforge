"""How often retrieval keeps every table and column the reference SQL reads. Needs no API calls.

python -m eval.recall spider-dev bird-dev
"""

import sqlite3
import sys
from concurrent.futures import ProcessPoolExecutor
from itertools import groupby

from eval.data import Item, load
from pipeline import schema
from pipeline.sandbox import connect


def columns_read(db, sql: str) -> set[tuple[str, str]]:
    """Ask SQLite which columns a query touches."""
    used = set()

    def note(action, table, column, *_):
        if action == sqlite3.SQLITE_READ and table and not table.startswith("sqlite_"):
            used.add((table.lower(), (column or "").lower()))
        return sqlite3.SQLITE_OK

    con = connect(db)
    con.set_authorizer(note)
    try:
        con.execute("EXPLAIN " + sql)
    finally:
        con.close()
    return used


def check(items: list[Item]) -> list[tuple[bool, bool, int, int]]:
    out = []
    for item in items:
        try:
            used = columns_read(item.db, item.gold)
        except sqlite3.Error:
            continue  # three Spider train references do not run
        kept = schema.retrieve(item.question, item.db)
        lower = {t.lower(): {c.lower() for c in cols} | {"", "rowid"} for t, cols in kept.items()}
        # Names absent from the schema are CTEs or subquery aliases.
        real = {t.name.lower() for t in schema.load(item.db)}
        used = {(t, c) for t, c in used if t in real}
        out.append((
            all(t in lower for t, _ in used), all(c in lower.get(t, ()) for t, c in used),
            len(schema.render(item.db)), len(schema.render(item.db, kept, item.question)),
        ))
    return out


if __name__ == "__main__":
    print("| Dataset | Questions | All tables kept | All columns kept | Schema size |\n| --- | --- | --- | --- | --- |")
    for name in sys.argv[1:]:
        items = sorted(load(name), key=lambda i: i.db_id)
        with ProcessPoolExecutor() as pool:
            rows = [r for part in pool.map(check, [list(g) for _, g in groupby(items, lambda i: i.db_id)]) for r in part]
        n = len(rows)
        tables, columns, full, pruned = (sum(r[i] for r in rows) for i in range(4))
        print(f"| {name} | {n} | {tables / n:.1%} | {columns / n:.1%} | {pruned / full:.0%} of full |")
