import json

import pytest

from app import accounts, board, db, guard, schools, service, watch
from tests.test_app import web  # noqa: F401

PW = "tkfkd-7782"


@pytest.fixture
def join(web, monkeypatch):
    monkeypatch.setenv("APP_SECRET", "test")
    accounts._secret.cache_clear()

    def _join(number="2023123456", school="knu"):
        web.cookies.clear()
        r = web.post("/api/login", json={"school": school, "number": number, "password": PW, "confirm": PW})
        assert r.json()["status"] == "ok", r.text
        return r.json()["user"]
    yield _join
    accounts._secret.cache_clear()


def login(web, **kw):
    return web.post("/api/login", json={"school": "knu", "number": "2023123456", "password": PW} | kw)


def write(web, title="질문 있어요", body="내용입니다 내용", **kw):
    return web.post("/api/posts", json={"category": "질문", "title": title, "body": body} | kw)


def test_signup_login_logout(web, join):
    assert login(web).json() == {"status": "new"}  # 확인 없이 바로 가입되지 않는다
    assert login(web, confirm="different").status_code == 422
    user = join()
    assert user["nickname"].startswith("경북대 ") and web.get("/api/session").json()["user"] == user
    assert "2023123456" not in str(db.rows("SELECT * FROM users")) and PW not in str(db.rows("SELECT * FROM users"))
    web.post("/api/logout")
    assert web.get("/api/session").json()["user"] is None
    assert login(web, password="wrong-one").status_code == 401
    assert login(web, password="wrong-one", confirm="wrong-one").status_code == 401  # 남의 학번을 덮어쓸 수 없다
    assert login(web).json()["user"] == user
    assert login(web, school="cu").json() == {"status": "new"}  # 같은 번호라도 학교가 다르면 다른 계정


def test_cookie_flags(web, join):
    join()
    web.cookies.clear()
    cookie = login(web).headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie


def test_short_password(web, join):
    # 처음 가입할 때는 첫 단계에서 바로 알려준다
    r = login(web, password="abc1234")
    assert r.status_code == 422 and "8자 이상" in r.json()["detail"]
    # 기준을 올리기 전에 가입한 회원은 짧은 비밀번호로도 로그인할 수 있다
    school = next(s for s in schools.all_schools() if s["id"] == "knu")
    accounts.create(school, accounts.number_hash(school, "2023123456"), "abc123")
    assert login(web, password="abc123").json()["status"] == "ok"


@pytest.mark.parametrize("password", ["12345", "abc1234", "12345678", "2023123456", "11111111"])
def test_weak_passwords(web, join, password):
    assert login(web, password=password, confirm=password).status_code == 422


def test_account_lock(web, join):
    join()
    web.cookies.clear()
    assert [login(web, password="nope-nope").status_code for _ in range(6)] == [401] * 5 + [429]
    assert login(web).status_code == 429


def test_board_permissions(web, join):
    assert write(web).status_code == 401
    join()
    pid = write(web, body="제 번호는 010-1234-5678 입니다").json()["id"]
    assert "[전화번호]" in web.get(f"/api/posts/{pid}").json()["body"]
    assert web.get(f"/api/posts/{pid}").json()["mine"]
    assert web.post(f"/api/posts/{pid}/comments", json={"body": "네"}).status_code == 200
    join("2024000001", "cu")
    assert web.get("/api/board/knu").json()[0]["comments"] == 1
    assert web.post(f"/api/posts/{pid}/comments", json={"body": "네"}).status_code == 403
    assert web.delete(f"/api/posts/{pid}").status_code == 404 and not web.get(f"/api/posts/{pid}").json()["mine"]
    join()
    assert web.delete(f"/api/posts/{pid}").status_code == 200
    assert db.rows("SELECT * FROM comments") == [] and web.get(f"/api/posts/{pid}").status_code == 404


@pytest.mark.parametrize("text, blocked", [
    ("꿀강 자리 팝니다", True), ("수강 자리 교환하실 분", True), ("강의 양도합니다", True),
    ("교환학생 과목 인정되나요", False), ("과목 교환학생 학점 인정", False), ("수강신청 언제 하나요", False)])
def test_trade_posts_are_blocked(text, blocked):
    assert bool(board.problem(text)) is blocked


def test_reports_hide_and_moderation(web, join):
    join()
    pid = write(web).json()["id"]
    for i in range(3):
        join(f"202400000{i}")
        for _ in range(2):  # 한 사람이 여러 번 신고해도 1건
            r = web.post("/api/reports", json={"kind": "post", "id": pid, "reason": "욕설"})
        assert web.get(f"/api/posts/{pid}").status_code == (404 if i == 2 else 200)
    auth = ("a", "pw")
    act = lambda action: web.post("/api/admin/moderate", json={"kind": "post", "id": pid, "action": action}, auth=auth)
    assert web.post("/api/admin/moderate", json={"kind": "post", "id": pid, "action": "restore"}).status_code == 401
    [item] = web.get("/api/admin/summary", auth=auth).json()["reported"]
    assert item["reports"] == 3 and item["hidden"]
    assert act("restore").status_code == 200 and web.get(f"/api/posts/{pid}").status_code == 200
    assert act("ban").status_code == 200 and web.get(f"/api/posts/{pid}").status_code == 404
    web.cookies.clear()
    assert login(web).status_code == 403


def test_delete_account_removes_everything(web, join):
    join("2024000001")
    other = write(web).json()["id"]
    join()
    mine = write(web).json()["id"]
    web.post(f"/api/posts/{other}/comments", json={"body": "댓글"})
    join("2024000001")
    web.post(f"/api/posts/{mine}/comments", json={"body": "댓글"})
    web.post("/api/reports", json={"kind": "post", "id": mine})
    web.cookies.clear()
    login(web)
    assert web.post("/api/account/delete", json={"password": "nope"}).status_code == 401
    assert web.post("/api/account/delete", json={"password": PW}).status_code == 200
    assert web.get("/api/session").json()["user"] is None
    assert [p["id"] for p in db.rows("SELECT id FROM posts")] == [other]
    assert not db.rows("SELECT 1 FROM comments") and not db.rows("SELECT 1 FROM reports") and len(db.rows("SELECT 1 FROM users")) == 1


def test_feedback(web):
    rule = web.get("/api/schools/knu/rules").json()[0]
    for ok in (True, False, False):
        assert web.post("/api/feedback", json={"school": "knu", "record_id": rule["id"], "solved": ok}).status_code == 200
    assert web.post("/api/feedback", json={"school": "cu", "record_id": rule["id"], "solved": True}).status_code == 404
    [f] = service.feedback_summary()
    assert (f["question"], f["solved"], f["unsolved"]) == (rule["question"], 1, 2)


def test_schedules(web):
    assert service.schedules() and all(e["start"] <= e["end"] for e in service.schedules())
    schools = {s["id"]: s["schedule"] for s in web.get("/api/schools").json()["schools"]}
    assert schools["cu"][0]["start"] == "2027-01-20" and schools["knu"] == []


def test_watch_detects_only_rule_changes(web, monkeypatch):
    page = "<p>조회수 10</p><p>최대 신청학점은 {}학점입니다</p><script>수강신청 {}</script><p>광고 {}</p>"
    state = {"html": page.format(18, 1, 1)}
    monkeypatch.setattr(watch, "sources", lambda: ["https://a", "https://b"])

    def fetch(url):
        if url == "https://b":
            raise OSError("down")
        return state["html"].encode()
    monkeypatch.setattr(watch, "fetch", fetch)
    assert watch.due() and watch.run() == {"checked": 2, "changed": 0, "errors": 1} and not watch.due()
    state["html"] = page.replace("10", "999").format(18, 2, 2)
    assert watch.run()["changed"] == 0
    state["html"] = page.format(21, 1, 1)
    assert watch.run()["changed"] == 1
    top = watch.status()[0]
    assert "21학점" in top["added"][0] and "18학점" in top["removed"][0]
    assert web.post("/api/admin/sources/accept", json={"url": "https://a"}, auth=("a", "pw")).status_code == 200
    assert watch.status()[0]["state"] == "error"
    assert json.loads(db.rows("SELECT baseline FROM sources WHERE url = 'https://a'")[0]["baseline"])
