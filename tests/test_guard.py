from uuid import uuid4

import pytest
from fastapi import HTTPException

from app import db, guard, settings, verify
from scripts.import_records import sync
from tests.test_app import web  # noqa: F401


def ask(web, session=None):
    return web.post("/api/chat", json={"session_id": session or str(uuid4()), "school": "knu", "question": "정원이 찼어요"})


def test_limiter_window(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(guard.time, "monotonic", lambda: now[0])
    limit = guard.Limiter((2, 60), (3, 3600))
    limit.check("a"); limit.check("a")
    with pytest.raises(HTTPException) as e:
        limit.check("a")
    assert e.value.status_code == 429 and 0 < int(e.value.headers["Retry-After"]) <= 61
    limit.check("b")  # 다른 IP에는 영향이 없다
    now[0] += 61
    limit.check("a")
    now[0] += 61
    with pytest.raises(HTTPException):
        limit.check("a")  # 1시간 한도
    now[0] += 3600
    limit.check("a")


def test_chat_is_rate_limited(web):
    assert [ask(web).status_code for _ in range(21)] == [200] * 20 + [429]
    assert web.post("/api/search", json={"school": "knu", "query": "정원"}).status_code == 200


def test_daily_budget_stops_chat(web, monkeypatch):
    monkeypatch.setenv("CHAT_DAILY_USD", "0.5")
    assert ask(web).status_code == 200
    with db.connect() as c:
        c.execute("UPDATE turns SET cost_usd = 0.5")
    assert ask(web).status_code == 503
    with db.connect() as c:
        c.execute("UPDATE turns SET created_at = datetime('now', '-1 day')")
    assert ask(web).status_code == 200


def test_login_failures_lock_even_the_right_password(web):
    good, bad = ("a", "pw"), ("a", "no")
    for _ in range(12):  # 성공한 로그인은 세지 않는다
        assert web.get("/api/admin/summary", auth=good).status_code == 200
    assert [web.get("/api/admin/summary", auth=bad).status_code for _ in range(11)] == [401] * 10 + [429]
    assert web.get("/api/admin/summary", auth=good).status_code == 429


def test_purge_and_forget(web):
    old, mine, other = str(uuid4()), str(uuid4()), str(uuid4())
    report = {"school": "knu", "category": "기타", "question": "제보 내용입니다"}
    for s in (old, mine, other):
        ask(web, s)
        web.post("/api/inquiries", json=report | {"session_id": s})
    with db.connect() as c:
        c.execute("UPDATE turns SET created_at = datetime('now', '-31 days'), cost_usd = 0.1 WHERE session_id = ?", (old,))
        c.execute("UPDATE inquiries SET created_at = datetime('now', '-91 days') WHERE session_id = ?", (old,))
    guard.purge()
    assert {r["session_id"] for r in db.rows("SELECT session_id FROM inquiries")} == {mine, other}
    [blank] = db.rows("SELECT * FROM turns WHERE session_id = ''")
    assert blank["question"] == blank["answer"] == "" and blank["cost_usd"] == 0.1
    assert web.delete("/api/me", headers={"X-Session-Id": mine}).status_code == 200
    assert [r["session_id"] for r in db.rows("SELECT session_id FROM inquiries")] == [other]
    assert not db.rows("SELECT 1 FROM turns WHERE session_id = ?", (mine,)) and db.rows("SELECT 1 FROM turns WHERE session_id = ?", (other,))


def test_public_mode_rejects_weak_admin(monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "1234567")
    for k in ("ADMIN_USER", "PUBLIC", "VERCEL"):
        monkeypatch.delenv(k, raising=False)
    assert guard.admin_problem() is None
    monkeypatch.setenv("PUBLIC", "1")
    assert "ADMIN_USER" in guard.admin_problem()
    monkeypatch.setenv("ADMIN_USER", "boss")
    assert "8자" in guard.admin_problem()
    monkeypatch.setenv("ADMIN_PASSWORD", "abcd1234")
    assert guard.admin_problem() is None


def test_vercel_settings(monkeypatch):
    for k in ("TURSO_DATABASE_URL", "APP_SECRET", "MAIL_MODE", "ANTHROPIC_API_KEY", "GEMINI_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("VERCEL", "1")
    with pytest.raises(RuntimeError, match="TURSO"):
        guard.check_settings()
    monkeypatch.setenv("TURSO_DATABASE_URL", "libsql://x")
    with pytest.raises(RuntimeError, match="APP_SECRET"):
        guard.check_settings()
    monkeypatch.setenv("APP_SECRET", "x" * 32)
    guard.check_settings()
    assert verify.required() and not verify.available() and not settings.chat_ready()


def test_cron_needs_secret(web, monkeypatch):
    monkeypatch.setenv("WATCH", "0")
    monkeypatch.delenv("CRON_SECRET", raising=False)
    assert web.get("/api/cron", headers={"Authorization": "Bearer "}).status_code == 401
    monkeypatch.setenv("CRON_SECRET", "s3cret")
    assert web.get("/api/cron", headers={"Authorization": "Bearer nope"}).status_code == 401
    assert web.get("/api/cron", headers={"Authorization": "Bearer s3cret"}).json() == {"checked": 0, "mailed": False}


def test_rules_sync_only_when_csv_changes(web):
    sync()
    assert db.meta("rules")
    with db.connect() as c:
        c.execute("DELETE FROM records")
    sync()
    assert not db.rows("SELECT 1 FROM records")
    with db.connect() as c:
        c.execute("UPDATE meta SET value = 'old' WHERE key = 'rules'")
    sync()
    assert db.rows("SELECT 1 FROM records")


def test_headers_and_body_size(web):
    r = web.get("/")
    assert "script-src 'self'" in r.headers["content-security-policy"] and "<script type=\"module\">" not in r.text
    assert web.get("/api/schools").headers["cache-control"] == "no-store"
    assert web.post("/api/search", content=b"x" * 40_000).status_code == 413
    assert web.get("/privacy").status_code == 200
