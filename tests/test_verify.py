import pytest

from app import accounts, db, guard, mailer, verify
from app.schools import all_schools, find
from tests.test_app import clear_limits, web  # noqa: F401
from tests.test_community import PW, join, login, write  # noqa: F401


@pytest.fixture
def mail(web, monkeypatch):
    """실제 발송만 바꿔치기하고 나머지는 smtp 모드 그대로 쓴다."""
    box = []
    for k, v in {"MAIL_MODE": "smtp", "SMTP_HOST": "h", "SMTP_USER": "u", "SMTP_PASSWORD": "p"}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(mailer, "send_code", lambda to, code: box.append((to, code)))
    monkeypatch.setattr("app.community.time.sleep", lambda s: None)
    return box


def send(web, email="hong@knu.ac.kr"):
    clear_limits()
    return web.post("/api/verify/send", json={"email": email})


def confirm(web, code):
    return web.post("/api/verify/confirm", json={"code": code})


def test_every_school_has_a_domain():
    for s in all_schools():
        assert s["email_domains"] and all("." in d and not d.startswith("www.") for d in s["email_domains"])


@pytest.mark.parametrize("school, email, ok", [
    ("knu", "Hong@KNU.ac.kr", "hong@knu.ac.kr"), ("kmu", "a@stu.kmu.ac.kr", "a@stu.kmu.ac.kr"), ("kiu", "1@kiu.kr", "1@kiu.kr"),
    ("knu", "hong+2@knu.ac.kr", "hong@knu.ac.kr"), ("knu", "a@gmail.com", None), ("knu", "a@yu.ac.kr", None),
    ("knu", "a@evilknu.ac.kr", None), ("knu", "a@knu.ac.kr.evil.com", None), ("knu", "a@x.com\r\nBcc: b@knu.ac.kr", None), ("knu", "a@b@knu.ac.kr", None)])
def test_email_rules(school, email, ok):
    assert verify.normalize(email, find(school)) == ok


def test_must_verify_before_writing(web, join, mail):
    assert join()["verified"] is False and web.get("/api/session").json()["verification"] is True
    assert write(web).status_code == 403
    assert web.post("/api/reports", json={"kind": "post", "id": 1}).status_code == 403
    assert send(web, "a@gmail.com").status_code == 422 and not mail
    r = send(web)
    assert r.json() == {"ok": True} and mail[0][0] == "hong@knu.ac.kr"  # smtp 모드에서는 번호를 응답에 넣지 않는다
    assert confirm(web, mail[0][1]).json()["user"]["verified"] is True
    assert write(web).status_code == 200
    assert "hong" not in str(db.rows("SELECT * FROM users")) + str(db.rows("SELECT * FROM codes"))


def test_code_limits(web, join, mail):
    join()
    send(web)
    wrong = "000000" if mail[0][1] != "000000" else "111111"
    assert [confirm(web, wrong).status_code for _ in range(5)] == [422] * 5
    assert confirm(web, mail[0][1]).status_code == 422  # 5번 틀리면 맞는 번호도 쓸 수 없다
    send(web)
    assert confirm(web, mail[1][1]).status_code == 200
    assert confirm(web, mail[1][1]).status_code == 422  # 한 번만 쓸 수 있다


def test_expired_and_replaced_codes(web, join, mail):
    join()
    send(web)
    with db.connect() as c:
        c.execute("UPDATE codes SET expires_at = datetime('now', '-1 minute')")
    assert confirm(web, mail[0][1]).status_code == 422
    send(web), send(web)
    if mail[1][1] != mail[2][1]:
        assert confirm(web, mail[1][1]).status_code == 422
    assert confirm(web, mail[2][1]).status_code == 200


def test_one_email_one_account(web, join, mail):
    join()
    send(web)
    confirm(web, mail[0][1])
    join("2024000001")
    assert send(web).status_code == 409 and send(web, "hong+a@knu.ac.kr").status_code == 409


def test_send_cooldown(web, join, mail):
    join()
    assert send(web).status_code == 200
    assert web.post("/api/verify/send", json={"email": "hong@knu.ac.kr"}).status_code == 429 and len(mail) == 1


def reset(web, email="hong@knu.ac.kr", number="2023123456"):
    clear_limits()
    return web.post("/api/reset/send", json={"school": "knu", "number": number, "email": email})


def new_password(web, code, password="newpass77"):
    return web.post("/api/reset/confirm", json={"school": "knu", "number": "2023123456", "code": code, "password": password})


def test_reset_verified_account(web, join, mail):
    join()
    send(web)
    confirm(web, mail[0][1])
    # 응답은 모두 같지만 메일은 등록된 이메일로만 간다
    same = [reset(web, "thief@knu.ac.kr").json(), reset(web, number="9999999999").json(), reset(web).json()]
    assert same == [{"ok": True}] * 3 and len(mail) == 2
    assert new_password(web, mail[1][1], "123456").status_code == 422
    assert new_password(web, mail[1][1]).status_code == 200
    assert web.get("/api/session").json()["user"] is None  # 기존 로그인은 모두 끊긴다
    assert login(web).status_code == 401 and login(web, password="newpass77").json()["user"]["verified"]


def test_student_can_reclaim_unverified_number(web, join, mail):
    join()  # 다른 사람이 내 학번으로 먼저 가입한 경우
    web.cookies.clear()
    reset(web, "me@knu.ac.kr")
    assert new_password(web, mail[0][1]).status_code == 200
    assert login(web).status_code == 401 and login(web, password="newpass77").json()["user"]["verified"]


def test_reset_code_cannot_verify(web, join, mail):
    join()
    reset(web)
    assert confirm(web, mail[0][1]).status_code == 422


def test_mail_failure_is_reported(web, join, mail, monkeypatch):
    def boom(to, code):
        raise OSError("smtp down")
    monkeypatch.setattr(mailer, "send_code", boom)
    join()
    assert send(web).status_code == 502


def test_mail_settings(monkeypatch):
    monkeypatch.setenv("PUBLIC", "1")
    monkeypatch.setenv("MAIL_MODE", "test")
    with pytest.raises(RuntimeError, match="test"):
        guard.check_settings()
    monkeypatch.setenv("MAIL_MODE", "smtp")
    for k in ("SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD"):
        monkeypatch.delenv(k, raising=False)
    with pytest.raises(RuntimeError, match="SMTP_HOST"):
        guard.check_settings()


def test_public_without_mail_keeps_board_read_only(web, join, monkeypatch):
    monkeypatch.setenv("PUBLIC", "1")
    join()
    assert write(web).status_code == 403 and send(web).status_code == 503 and web.get("/api/board/knu").status_code == 200


def test_old_users_table_gets_columns(tmp_path, monkeypatch):
    monkeypatch.setenv("CHATBOT_DB", str(tmp_path / "old.db"))
    import sqlite3
    c = sqlite3.connect(tmp_path / "old.db")
    c.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, school TEXT, number_hash TEXT, nickname TEXT, pw_hash TEXT, banned INTEGER, created_at TEXT)")
    c.execute("INSERT INTO users VALUES (1, 'knu', 'h', '경북대 1', 'p', 0, '')")
    c.commit(), c.close()
    assert db.rows("SELECT verified, email_hash FROM users") == [{"verified": 0, "email_hash": None}]


def test_message_content(monkeypatch):
    sent = []

    class Server:
        def __init__(self, *a, **k): pass
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def login(self, *a): sent.append(a)
        def send_message(self, m): sent.append(m)
    monkeypatch.setattr(mailer.smtplib, "SMTP_SSL", Server)
    for k, v in {"SMTP_HOST": "h", "SMTP_USER": "guide@example.com", "SMTP_PASSWORD": "p"}.items():
        monkeypatch.setenv(k, v)
    mailer.send_code("hong@knu.ac.kr", "123456")
    m = sent[1]
    assert "123456" in m["Subject"] and m["To"] == "hong@knu.ac.kr" and "비공식" in m.get_content() and accounts
