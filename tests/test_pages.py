import re

import pytest

from app import db, mailer, notify, service
from app.schools import all_schools
from tests.test_app import web  # noqa: F401
from tests.test_community import join, write  # noqa: F401


def og(html, name):
    return re.search(rf'property="og:{name}" content="([^"]*)"', html)[1]


def test_previews_have_absolute_images(web):
    for path in ("/", "/schedule", "/s/knu", "/s/knu/full"):
        html = web.get(path).text
        assert og(html, "image") == "http://testserver/assets/og.png" and "{{" not in html
    image = web.get("/assets/og.png").content
    assert image[:4] == b"\x89PNG" and int.from_bytes(image[16:20]) == 1200 and int.from_bytes(image[20:24]) == 630


def test_share_page(web):
    html = web.get("/s/knu/full").text
    assert "경북대학교" in og(html, "title") and "정원" in og(html, "title") and len(og(html, "description")) <= 100
    assert 'url=/#knu/full"' in html
    assert "아직 확인하지 못했습니다" in og(web.get("/s/ytus/full").text, "description")
    for bad in ("/s/nope", "/s/knu/nope"):
        assert web.get(bad).status_code == 404


def test_host_header_cannot_inject(web):
    html = web.get("/", headers={"host": 'x"><script>'}).text
    assert "<script>" not in html and og(html, "image").startswith("http://127.0.0.1")


def test_past_schedules_are_only_a_reference(web):
    schools = {s["id"]: s for s in web.get("/api/schools").json()["schools"]}
    assert schools["knu"]["past"][0]["basis"] == "2026학년도 1학기" and schools["knu"]["schedule"] == []
    assert "VEVENT" not in web.get("/api/schools/knu/calendar.ics").text
    upcoming = {e["school"] for e in service.schedules()}
    assert not upcoming & {e["school"] for e in service.past_schedules()}
    # 영남신학대만 어느 일정도 없다
    assert [s["id"] for s in all_schools() if not schools[s["id"]]["schedule"] and not schools[s["id"]]["past"]] == ["ytus"]


@pytest.fixture
def box(monkeypatch):
    sent = []
    for k, v in {"MAIL_MODE": "smtp", "SMTP_HOST": "h", "SMTP_USER": "u", "SMTP_PASSWORD": "p", "ADMIN_EMAIL": "me@example.com", "SITE_URL": "https://x.kr"}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(mailer, "send", lambda to, subject, body: sent.append((to, subject, body)))
    return sent


def test_digest_only_when_there_is_news(web, join, monkeypatch, box):
    monkeypatch.setenv("MAIL_MODE", "")
    join()
    pid = write(web, body="비밀스러운 본문").json()["id"]
    join("2024000001")
    web.post("/api/reports", json={"kind": "post", "id": pid, "reason": "욕설"})
    web.post("/api/inquiries", json={"session_id": "0" * 8 + "-0000-4000-8000-" + "0" * 12, "school": "cu", "category": "기타", "question": "비밀스러운 제보"})
    assert not notify.send_digest() and not box  # 메일을 켜기 전에는 표시도 남기지 않는다
    monkeypatch.setenv("MAIL_MODE", "smtp")
    assert notify.send_digest()
    to, subject, body = box[0]
    assert to == "me@example.com" and "정보 제보 1건" in body and "신고 1건: 경북대학교 1건" in body and "https://x.kr/admin" in body
    assert "비밀스러운" not in body
    assert not notify.send_digest() and len(box) == 1  # 같은 소식을 두 번 보내지 않는다


def test_digest_reports_source_changes_and_retries(web, monkeypatch, box):
    url = service.schedules()[0]["source"]
    with db.connect() as c:
        c.execute("INSERT INTO sources (url, baseline, latest) VALUES (?, '[\"a\"]', '[\"b\"]')", (url,))

    def boom(*a):
        raise OSError("smtp")
    ok = mailer.send
    monkeypatch.setattr(mailer, "send", boom)
    assert not notify.send_digest()
    monkeypatch.setattr(mailer, "send", ok)
    assert notify.send_digest() and "바뀐 곳 1곳" in box[0][2]
    assert not notify.send_digest()
