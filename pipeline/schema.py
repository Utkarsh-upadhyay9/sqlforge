"""Read a SQLite schema, pick the parts a question needs, and render them for a prompt."""

import re
from collections import deque
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import numpy as np

from pipeline.sandbox import connect

MAX_TABLES = 6
MAX_COLUMNS = 15
MAX_LISTED = 20  # columns with at most this many distinct values are listed in full
EMBEDDER = "minishlab/potion-base-8M"


@dataclass
class Column:
    name: str
    type: str
    pk: bool
    comment: str = ""
    values: list = field(default_factory=list)


@dataclass
class Table:
    name: str
    columns: list[Column]
    fks: list[tuple[str, str, str]] = field(default_factory=list)  # (column, other table, other column)


def quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def load(path: str | Path) -> tuple[Table, ...]:
    path = Path(path)
    return _load(path, path.stat().st_mtime_ns)


@lru_cache(maxsize=256)
def _load(path: Path, _mtime: int) -> tuple[Table, ...]:
    con = connect(path, timeout_s=20)
    try:
        ddl = con.execute(
            "SELECT name, sql FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY rowid"
        ).fetchall()
        tables = []
        for name, sql in ddl:
            comments = dict(re.findall(r'^\s*["`\[]?(\w+)[^\n]*?--\s*([^\n]+)$', sql or "", re.M))
            columns = []
            for _, col, type_, _, _, pk in con.execute(f"PRAGMA table_info({quote(name)})"):
                values = [v for (v,) in con.execute(
                    f"SELECT DISTINCT v FROM (SELECT {quote(col)} AS v FROM {quote(name)}"
                    f" WHERE {quote(col)} IS NOT NULL LIMIT 20000) LIMIT 2000"
                )]
                columns.append(Column(col, type_, bool(pk), comments.get(col, ""), values))
            tables.append(Table(name, columns))
        by_name = {t.name.lower(): t for t in tables}
        for t in tables:
            for fk in con.execute(f"PRAGMA foreign_key_list({quote(t.name)})"):
                other = by_name.get(fk[2].lower())
                if other:
                    # A foreign key without a target column points at the primary key.
                    target = fk[4] or next((c.name for c in other.columns if c.pk), other.columns[0].name)
                    t.fks.append((fk[3], other.name, target))
        return tuple(tables)
    finally:
        con.close()


@lru_cache(maxsize=1)
def _embedder():
    from model2vec import StaticModel

    return StaticModel.from_pretrained(EMBEDDER)


def embed(texts: list[str]) -> np.ndarray:
    vectors = _embedder().encode(texts)
    return vectors / np.maximum(np.linalg.norm(vectors, axis=1, keepdims=True), 1e-9)


def _words(name: str) -> str:
    return re.sub(r"[_\W]+", " ", re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name)).lower()


@lru_cache(maxsize=256)
def _column_vectors(path: Path, mtime: int) -> np.ndarray:
    return embed([
        f"{_words(t.name)} {_words(c.name)} {c.comment} {' '.join(str(v)[:30] for v in c.values[:3])}"
        for t in _load(path, mtime) for c in t.columns
    ])


def _mentions(question: str, column: Column) -> list[str]:
    """Stored text values that appear word for word in the question, in the database's own spelling."""
    question = question.lower()
    return [
        v for v in column.values
        if isinstance(v, str) and 3 <= len(v.strip()) <= 60 and v.strip().lower() in question
        and re.search(rf"(?<!\w){re.escape(v.strip().lower())}(?!\w)", question)
    ][:3]


def _path(tables: tuple[Table, ...], start: str, goal: str) -> list[str]:
    links = {t.name: set() for t in tables}
    for t in tables:
        for _, other, _ in t.fks:
            links[t.name].add(other)
            links[other].add(t.name)
    previous, queue = {start: None}, deque([start])
    while queue:
        node = queue.popleft()
        if node == goal:
            path = []
            while node:
                path.append(node)
                node = previous[node]
            return path
        for n in sorted(links[node] - previous.keys()):
            previous[n] = node
            queue.append(n)
    return []


def retrieve(question: str, path: str | Path) -> dict[str, set[str]]:
    """Relevant tables mapped to their relevant columns."""
    path = Path(path)
    tables = load(path)
    scores = _column_vectors(path, path.stat().st_mtime_ns) @ embed([question])[0]
    column_score = dict(zip(((t.name, c.name) for t in tables for c in t.columns), scores.tolist()))
    mentioned = {(t.name, c.name) for t in tables for c in t.columns if _mentions(question, c)}

    ranked = sorted(
        tables, key=lambda t: max(column_score[t.name, c.name] + ((t.name, c.name) in mentioned) for c in t.columns),
        reverse=True,
    )
    keep = [t.name for t in ranked[:MAX_TABLES]]
    # Bridge tables rarely resemble the question, so add whatever joins the best match to the rest.
    for name in keep[1:]:
        keep += [n for n in _path(tables, keep[0], name) if n not in keep]

    result = {}
    for t in tables:
        if t.name in keep:
            best = sorted(t.columns, key=lambda c: column_score[t.name, c.name], reverse=True)[:MAX_COLUMNS]
            result[t.name] = {c.name for c in best} | {c.name for c in t.columns if c.pk or (t.name, c.name) in mentioned}
    for t in tables:
        for column, other, target in t.fks:
            if t.name in result and other in result:
                result[t.name].add(column)
                result[other].add(target)
    return result


def render(path: str | Path, selected: dict[str, set[str]] | None = None, question: str = "") -> str:
    """The schema as text: all of it, or only `selected`, with values the question mentions pointed out."""
    lines, joins = [], []
    for t in load(path):
        if selected is not None and t.name not in selected:
            continue
        lines.append(f"TABLE {quote(t.name)}")
        for c in t.columns:
            if selected is not None and c.name not in selected[t.name]:
                continue
            notes = [c.comment] if c.comment else []
            shown = c.values if len(c.values) <= MAX_LISTED else c.values[:3]
            if shown:
                notes.append(("values: " if len(c.values) <= MAX_LISTED else "e.g. ") + ", ".join(repr(v)[:50] for v in shown))
            if question and (hits := _mentions(question, c)):
                notes.append("question mentions " + ", ".join(repr(v) for v in hits))
            lines.append(f"  {quote(c.name)} {c.type}{' PRIMARY KEY' if c.pk else ''}" + (f" -- {'; '.join(notes)}" if notes else ""))
        joins += [
            f"  {quote(t.name)}.{quote(a)} = {quote(o)}.{quote(b)}" for a, o, b in t.fks
            if selected is None or o in selected
        ]
    return "\n".join(lines + (["JOINS"] + joins if joins else []))
