"""Run untrusted SQL against a SQLite file: read-only, one SELECT, bounded time, memory and rows.

SQLite itself enforces each limit; nothing here tries to recognise bad SQL by its text.
"""

import os
import sqlite3
import time
from dataclasses import dataclass, field
from pathlib import Path

TIMEOUT_S = 5.0
MAX_ROWS = 1_000
# Built-ins such as instr() are quadratic and cannot be interrupted mid-call, so values must stay small.
MAX_VALUE_BYTES = 100_000
MAX_SQL_BYTES = 10_000
MAX_RESULT_BYTES = 20_000_000
MAX_HEAP_BYTES = int(os.environ.get("SQLFORGE_MAX_HEAP_MB", "256")) * 1_000_000

_ALLOWED = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION, sqlite3.SQLITE_RECURSIVE}


@dataclass
class Result:
    columns: list[str] = field(default_factory=list)
    rows: list[tuple] = field(default_factory=list)
    error: str | None = None
    truncated: bool = False
    seconds: float = 0.0


def connect(path: str | Path, timeout_s: float = TIMEOUT_S) -> sqlite3.Connection:
    """Read-only connection whose queries are interrupted timeout_s from now."""
    uri = Path(path).resolve().as_uri() + "?mode=ro&immutable=1"
    con = sqlite3.connect(uri, uri=True, isolation_level=None)
    con.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, MAX_VALUE_BYTES)
    con.setlimit(sqlite3.SQLITE_LIMIT_SQL_LENGTH, MAX_SQL_BYTES)
    con.setlimit(sqlite3.SQLITE_LIMIT_ATTACHED, 0)
    con.execute("PRAGMA trusted_schema=OFF")
    # Sorts stay in memory, where the heap limit stops them, instead of filling the disk.
    con.execute("PRAGMA temp_store=MEMORY")
    con.execute(f"PRAGMA hard_heap_limit={MAX_HEAP_BYTES}")
    con.text_factory = lambda b: b.decode("utf-8", "replace")
    deadline = time.monotonic() + timeout_s
    con.set_progress_handler(lambda: time.monotonic() > deadline, 100)
    return con


def _authorize(action, arg1, arg2, db, trigger):
    if action == sqlite3.SQLITE_FUNCTION and (arg2 or "").lower() == "load_extension":
        return sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_OK if action in _ALLOWED else sqlite3.SQLITE_DENY


def run(path: str | Path, sql: str, timeout_s: float = TIMEOUT_S, max_rows: int = MAX_ROWS) -> Result:
    start = time.monotonic()
    result = Result()
    con = None
    try:
        con = connect(path, timeout_s)
        con.set_authorizer(_authorize)
        cur = con.execute(sql)
        if cur.description is None:
            result.error = "Not a SELECT statement"
        else:
            result.columns = [d[0] for d in cur.description]
            size = 0
            for row in cur:
                size += sum(len(v) if isinstance(v, (str, bytes)) else 8 for v in row)
                if len(result.rows) == max_rows or size > MAX_RESULT_BYTES:
                    result.truncated = True
                    break
                result.rows.append(row)
    except MemoryError:
        result.error = "Query used too much memory"
    except (sqlite3.Error, sqlite3.Warning, ValueError, OverflowError) as e:
        result.error = {
            "interrupted": f"Query exceeded {timeout_s:g} s",
            "not authorized": "Only read-only SELECT statements are allowed",
        }.get(str(e), str(e))
    finally:
        if con:
            con.close()
    if result.error:
        result.rows, result.columns = [], []
    result.seconds = time.monotonic() - start
    return result
