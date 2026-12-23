"""Turn an uploaded SQLite file or CSV into a database the pipeline can read."""

import csv
import io
import re
import sqlite3
from pathlib import Path

from pipeline import schema

MAX_UPLOAD_BYTES = 10_000_000
MAX_CSV_COLUMNS = 200
# The schema goes into every prompt, so a huge one would be an easy way to burn the API budget.
MAX_SCHEMA_CHARS = 60_000


class BadUpload(Exception):
    pass


def save(data: bytes, filename: str, path: Path) -> None:
    """Write a readable database to `path` or raise BadUpload, leaving nothing behind."""
    try:
        if data.startswith(b"SQLite format 3\x00"):
            path.write_bytes(data)
        else:
            _from_csv(data, filename, path)
        tables = schema.load(path)
        if not any(t.columns for t in tables):
            raise BadUpload("The file has no tables.")
        if len(schema.render(path)) > MAX_SCHEMA_CHARS:
            raise BadUpload("The schema is too large for this demo.")
    except (sqlite3.Error, MemoryError) as e:
        path.unlink(missing_ok=True)
        raise BadUpload(f"SQLite could not read the file: {e}") from e
    except BadUpload:
        path.unlink(missing_ok=True)
        raise


def _from_csv(data: bytes, filename: str, path: Path) -> None:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as e:
        raise BadUpload("Upload a SQLite database or a UTF-8 CSV file.") from e
    try:
        dialect = csv.Sniffer().sniff(text[:10_000], ",;\t|")
    except csv.Error:
        dialect = csv.excel
    try:
        rows = [r for r in csv.reader(io.StringIO(text, newline=""), dialect) if r]
    except csv.Error as e:
        raise BadUpload(f"The CSV could not be read: {e}") from e
    if len(rows) < 2:
        raise BadUpload("The CSV needs a header row and at least one data row.")
    if len(rows[0]) > MAX_CSV_COLUMNS:
        raise BadUpload(f"The CSV has more than {MAX_CSV_COLUMNS} columns.")

    columns: list[str] = []
    for i, name in enumerate(rows[0], 1):
        name = re.sub(r"[\x00\"]", "", name).strip()[:60] or f"column_{i}"
        while name.lower() in (c.lower() for c in columns):
            name += "_2"
        columns.append(name)
    width = len(columns)
    body = [[v.strip() or None for v in (r + [""] * width)[:width]] for r in rows[1:]]
    types = [_type([r[i] for r in body]) for i in range(width)]
    table = re.sub(r"\W+", "_", Path(filename).stem).strip("_")[:40] or "data"
    if table.lower().startswith("sqlite_"):
        table = "t_" + table

    con = sqlite3.connect(path)
    try:
        # Column types make SQLite convert the text to numbers on insert.
        con.execute(f"CREATE TABLE {schema.quote(table)} ({', '.join(f'{schema.quote(c)} {t}' for c, t in zip(columns, types))})")
        con.executemany(f"INSERT INTO {schema.quote(table)} VALUES ({', '.join('?' * width)})", body)
        con.commit()
    finally:
        con.close()


def _type(values: list[str | None]) -> str:
    present = [v for v in values if v is not None]
    # Leading zeros mark codes such as postcodes, which must stay text.
    if present and all(re.fullmatch(r"-?(0|[1-9]\d{0,17})", v) for v in present):
        return "INTEGER"
    if present and all(re.fullmatch(r"-?(0|[1-9]\d*)(\.\d+)?([eE][+-]?\d+)?", v) for v in present):
        return "REAL"
    return "TEXT"
