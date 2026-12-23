import sqlite3

import pytest
from fastapi.testclient import TestClient

from app import main, samples
from app.uploads import BadUpload, save
from pipeline.sandbox import run


@pytest.fixture
def client(make_llm, monkeypatch):
    monkeypatch.setattr(main, "llm", make_llm(lambda p: "```sql\nSELECT name FROM author ORDER BY id LIMIT 2\n```"))
    main.hits.clear()
    return TestClient(main.app)


def ask(client, mode="full", db="library", question="Name two authors"):
    return client.post("/api/ask", json={"db": db, "question": question, "mode": mode})


def test_page_and_ask(client):
    assert "SQLforge" in client.get("/").text
    full, baseline = ask(client).json(), ask(client, "baseline").json()
    assert len(full["candidates"]) == 3 and len(baseline["candidates"]) == 1
    assert len(full["result"]["rows"]) == 2 and full["cost"] > baseline["cost"] > 0


def test_drafts_that_agree_share_a_group(client, make_llm, monkeypatch):
    replies = ["SELECT 1", "SELECT 2", "SELECT 1.0", "SELECT nope", "SELECT 2", "SELECT still_nope"]
    monkeypatch.setattr(main, "llm", make_llm([f"```sql\n{r}\n```" for r in replies]))
    assert [c["group"] for c in ask(client).json()["candidates"]] == [0, 1, 0, 3, 1]


def test_edited_sql_is_sandboxed(client):
    assert client.post("/api/run", json={"db": "library", "sql": "SELECT x'00ff', 9e999, 9007199254740993"}).json()["rows"] == [
        ["0x00ff", "inf", "9007199254740993"]]
    assert client.post("/api/run", json={"db": "library", "sql": "DELETE FROM book"}).json()["error"]
    assert client.post("/api/run", json={"db": "../data/library", "sql": "SELECT 1"}).status_code == 404


def test_upload_then_query(client):
    r = client.post("/api/upload?name=../../My sales.csv", content=b"zip,amount,note\n01234,10,a\n99999,2.5,\n")
    db = r.json()["id"]
    out = client.post("/api/run", json={"db": db, "sql": 'SELECT * FROM "My_sales"'}).json()
    assert out["rows"] == [["01234", 10.0, "a"], ["99999", 2.5, None]]
    assert client.post("/api/upload", content=b"x" * (main.MAX_UPLOAD_BYTES + 1)).status_code == 413
    assert client.post("/api/upload", content=b"SQLite format 3\x00garbage").status_code == 400
    assert client.post("/api/upload", content=b"\xff\xfe\x00").status_code == 400


def test_upload_details(tmp_path):
    path = tmp_path / "u.sqlite"
    save("a,A,\n1,2,3\n4;x,5\n".encode(), "sqlite_x.csv", path)
    assert run(path, "SELECT * FROM t_sqlite_x").columns == ["a", "A_2", "column_3"]
    huge = tmp_path / "huge.sqlite"
    con = sqlite3.connect(huge)
    for i in range(40):
        con.execute(f"CREATE TABLE t{i} ({', '.join(f'column_number_{j} TEXT' for j in range(100))})")
    con.close()
    with pytest.raises(BadUpload, match="too large"):
        save(huge.read_bytes(), "huge.db", path)
    assert not path.exists()


def test_rate_limit_cannot_be_dodged_with_a_forged_header(client, monkeypatch):
    monkeypatch.setenv("SQLFORGE_PROXY_HOPS", "1")
    codes = [client.post("/api/run", json={"db": "library", "sql": "SELECT 1"},
                         headers={"x-forwarded-for": f"10.0.0.{i}, 203.0.113.9"}).status_code for i in range(21)]
    assert codes == [200] * 20 + [429]
    assert client.post("/api/run", json={"db": "library", "sql": "SELECT 1"},
                       headers={"x-forwarded-for": "203.0.113.10"}).status_code == 200


def test_saved_answers_take_over_when_the_cap_is_hit(client, make_llm, monkeypatch):
    monkeypatch.setattr(main, "llm", make_llm(lambda p: "", cap=0))
    assert "budget" in ask(client).json()["detail"]
    monkeypatch.setattr(samples, "saved", lambda: {samples.key("library", "full", "Name two authors"): {"sql": "SELECT 1"}})
    assert ask(client, question=" name two AUTHORS ").json() == {"sql": "SELECT 1", "saved": True}
    monkeypatch.setenv("SQLFORGE_CACHED_ONLY", "1")
    assert ask(client).json()["saved"]


def test_missing_credentials_are_explained(client, make_llm, monkeypatch):
    def fail(params):
        raise TypeError("Could not resolve authentication method")

    monkeypatch.setattr(main, "llm", make_llm(fail))
    r = ask(client)
    assert r.status_code == 503 and "not reachable" in r.json()["detail"]
