import sqlite3

import pytest
from fastapi import HTTPException

from app import cli, db, guard, turso


def test_round_trip_types(fake_turso):
    [r] = db.rows("SELECT ? a, ? b, ? c, ? d, ? e", (None, 3, 1.5, "한글 'x'", True))
    assert r == {"a": None, "b": 3, "c": 1.5, "d": "한글 'x'", "e": 1}


def test_commit_and_rollback(fake_turso):
    with db.connect() as c:
        c.execute("INSERT INTO meta VALUES ('a', '1')")
    with pytest.raises(ZeroDivisionError), db.connect() as c:
        c.execute("INSERT INTO meta VALUES ('b', '1')")
        1 / 0
    with pytest.raises(sqlite3.IntegrityError), db.connect() as c:
        c.execute("INSERT INTO meta VALUES ('c', '1')")
        c.execute("INSERT INTO meta VALUES ('a', '2')")
    assert [r["key"] for r in db.rows("SELECT key FROM meta")] == ["a"]


def test_failed_batch_is_rolled_back(fake_turso):
    with pytest.raises(sqlite3.IntegrityError), db.connect() as c:
        c.executemany("INSERT INTO meta VALUES (:k, 'v')", [{"k": "x"}, {"k": "x"}, {"k": "y"}])
    assert db.rows("SELECT * FROM meta") == []


def test_reads_use_one_request(fake_turso):
    db.rows("SELECT 1")
    before = fake_turso.calls
    db.rows("SELECT 1")
    assert fake_turso.calls == before + 1


def test_insert_returns_id_and_unused_connection_is_silent(fake_turso):
    assert db.insert("feedback", {"school": "a", "category": "b", "question": "c", "solved": True}) == 1
    before = fake_turso.calls
    with db.connect():
        pass
    assert fake_turso.calls == before


def test_shared_limit_counts_across_servers(fake_turso, monkeypatch):
    monkeypatch.setattr(guard.time, "time", lambda: 1_000_000.0)
    one, two = guard.Limiter((3, 60), name="t"), guard.Limiter((3, 60), name="t")  # 서로 다른 서버
    one.check("1.2.3.4"), two.check("1.2.3.4"), one.check("1.2.3.4")
    with pytest.raises(HTTPException) as e:
        two.check("1.2.3.4")
    assert e.value.status_code == 429 and int(e.value.headers["Retry-After"]) <= 60
    two.check("5.6.7.8")
    assert "1.2.3.4" not in str(db.rows("SELECT * FROM limits"))
    monkeypatch.setattr(guard.time, "time", lambda: 1_000_060.0)
    two.check("1.2.3.4")


def test_http_error_is_reported(monkeypatch):
    import httpx2
    monkeypatch.setenv("TURSO_DATABASE_URL", "libsql://fake.turso.io")
    monkeypatch.setattr(turso, "_http", lambda: httpx2.Client(transport=httpx2.MockTransport(lambda r: httpx2.Response(401, text="bad token"))))
    with pytest.raises(sqlite3.OperationalError, match="401"):
        turso.once("SELECT 1")


def test_db_check(fake_turso, capsys):
    assert cli.main(["db-check"]) == 0
    assert "Turso: 문제없음" in capsys.readouterr().out
