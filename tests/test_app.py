import json
from pathlib import Path
from uuid import uuid4

import anthropic
import httpx2
import pytest
from fastapi.testclient import TestClient

from app import chatbot, db, guard, main
from app.pricing import cost
from app.privacy import mask
from app.schools import SYMPTOMS, all_schools, find
from app.search import SearchIndex
from eval import run_eval
from scripts.import_records import DEFAULT, convert, read_csv

ROOT = Path(__file__).parent.parent
RECORDS = convert(read_csv(DEFAULT))
CU = [r for r in RECORDS if r["school"] == "대구가톨릭대학교"]
OVER = next(r["id"] for r in CU if r["category"] == "학점초과")


def fake_claude(body, stop_reason="end_turn", seen=None, **extra):
    """실제 SDK를 쓰되 네트워크 응답만 바꾼다."""
    def handler(request):
        if seen is not None:
            seen.append(json.loads(request.content))
        return httpx2.Response(200, json={
            "id": "msg_1", "type": "message", "role": "assistant", "model": "claude-opus-5-6",
            "content": [{"type": "text", "text": body if isinstance(body, str) else json.dumps(body)}],
            "stop_reason": stop_reason, "stop_sequence": None,
            "usage": {"input_tokens": 1000, "output_tokens": 200, "cache_read_input_tokens": 1000,
                      "cache_creation_input_tokens": 0, **extra}})
    return anthropic.Anthropic(api_key="test", http_client=anthropic.DefaultHttpxClient(
        transport=httpx2.MockTransport(handler)))


def clear_limits():
    for limiter in guard.ALL:
        limiter.hits.clear()
    if db.remote():
        with db.connect() as c:
            c.execute("DELETE FROM limits")


@pytest.fixture
def web(tmp_path, monkeypatch):
    monkeypatch.setenv("CHATBOT_DB", str(tmp_path / "t.db"))
    monkeypatch.setenv("CHATBOT_MODE", "demo")
    monkeypatch.setenv("ADMIN_PASSWORD", "pw")
    monkeypatch.delenv("ADMIN_USER", raising=False)
    monkeypatch.delenv("MAIL_MODE", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    db.replace_records(RECORDS)
    clear_limits()
    return TestClient(main.app)


@pytest.mark.parametrize("raw, masked", [
    ("학번 20231234입니다", "학번 [학번]입니다"),
    ("010-1234-5678로 연락주세요", "[전화번호]로 연락주세요"),
    ("01012345678", "[전화번호]"),
    ("990101-1234567", "[주민번호]"),
    ("메일은 a.b@school.ac.kr입니다", "메일은 [이메일]입니다"),
    ("이름은 홍길동입니다", "이름은 [이름]입니다"),
    ("김철수 교수님 수업", "[이름] 교수님 수업"),
    ("담당 교수님 승인, 장학생 학생", "담당 교수님 승인, 장학생 학생"),
    ("신청한 학생과 이수한 학생", "신청한 학생과 이수한 학생"),
    ("053-123-4567", "[전화번호]"),
    ("18학점, 2026-08-10", "18학점, 2026-08-10"),
])
def test_mask(raw, masked):
    assert mask(raw) == masked


def test_import_rejects_bad_rows():
    row = {"학교": "경북대", "분류": "정원초과", "질문": "q", "답변": "a", "기준": "공지", "출처": "https://knu.ac.kr"}
    assert convert([row])[0]["school"] == "경북대학교"
    for bad in ({"학교": "서울대학교"}, {"분류": "없음"}, {"출처": ""}, {"출처": "javascript:alert(1)"}):
        with pytest.raises(SystemExit):
            convert([row | bad])
    with pytest.raises(SystemExit):
        convert([{"질문": "q"}])


def test_find_school():
    assert find("대가대")["id"] == "cu" and find("금오공대")["id"] == "kumoh" and find("knu")["id"] == "knu"
    assert find("대구대")["id"] == "daegu" and find("계명대")["id"] == "kmu"
    assert find("영진전문대") is None and find("대구") is None and find("") is None and find("서울대") is None
    ids = [s["id"] for s in all_schools()]
    assert len(set(ids)) == len(ids) and all(s["url"].startswith("https://") for s in all_schools())


def test_golden_set_is_consistent():
    cases = [json.loads(x) for x in (ROOT / "eval/golden.jsonl").read_text("utf-8").splitlines()]
    assert len({c["id"] for c in cases}) == len(cases)
    for c in cases:
        name = find(c["school"])["name"]
        assert c["facts"] and c["status"] in chatbot.SCHEMA["properties"]["status"]["enum"]
        assert c["category"] is None or any(r["school"] == name and r["category"] == c["category"] for r in RECORDS)


def test_claude_request_and_cost():
    seen = []
    client = fake_claude({"status": "answered", "answer": "18학점입니다.", "source_ids": [OVER, 999]}, seen=seen)
    reply = chatbot.ask("최대 몇 학점?", SearchIndex(CU), [{"question": "안녕", "answer": "네"}],
                        school="대구가톨릭대학교", client=client)
    assert [s["id"] for s in reply.sources] == [OVER]  # 검색되지 않은 id는 버린다
    assert reply.usage.cost_usd == pytest.approx((1000 * 4 + 200 * 20 + 1000 * 0.2) / 1e6)
    assert "<school>대구가톨릭대학교</school>" in seen[0]["messages"][-1]["content"]
    assert seen[0]["fallbacks"] == "default"
    assert [m["role"] for m in seen[0]["messages"]] == ["user", "assistant", "user"]


def test_refusal_goes_to_human_and_fallback_is_priced_per_model():
    parts = [{"type": "message", "model": "claude-opus-5-6", "input_tokens": 10, "output_tokens": 0,
              "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0},
             {"type": "fallback_message", "model": "unknown", "input_tokens": 10, "output_tokens": 5,
              "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}]
    reply = chatbot.ask("질문", SearchIndex(CU), school="x", client=fake_claude("", "refusal", iterations=parts))
    assert reply.status == "needs_human" and reply.usage.input_tokens == 20 and reply.usage.cost_usd is None


def test_history_helps_followups_without_overriding_topic_change(monkeypatch):
    monkeypatch.setenv("CHATBOT_MODE", "demo")
    index, history = SearchIndex(CU), [{"question": "최대 몇 학점까지 신청할 수 있나요?", "answer": "18학점"}]
    changed = chatbot.ask("정원이 찬 과목은 어떻게 신청하나요?", index, history, school="x")
    assert changed.sources[0]["category"] == "정원초과"
    followup = chatbot.ask("4.0 넘으면요?", index, history, school="x")
    assert OVER in [r["id"] for r in followup.retrieved]


def test_cost_unknown_model():
    assert cost("nope", 1, 1) is None


def test_chat_uses_only_the_chosen_school(web):
    session = str(uuid4())
    for school, expected in (("kmu", "계명대학교"), ("knu", "경북대학교")):
        r = web.post("/api/chat", json={"session_id": session, "school": school, "question": "20231234 정원이 찼어요"}).json()
        assert {s["school"] for s in db.rows("SELECT school FROM records WHERE id = ?", (r["sources"][0]["id"],))} == {expected}
        assert r["sources"][0]["source"].startswith("https://")
    assert "20231234" not in str(db.rows("SELECT * FROM turns"))
    assert [t["school"] for t in db.rows("SELECT school FROM turns ORDER BY id")] == ["계명대학교", "경북대학교"]


def test_school_without_rules_is_not_guessed(web):
    body = {"session_id": str(uuid4()), "school": "ytus", "question": "정원이 찼어요"}
    assert web.post("/api/chat", json=body).status_code == 409
    assert web.post("/api/search", json={"school": "ytus", "query": "정원"}).json() == []
    assert web.get("/api/schools/nope/rules").status_code == 404


def test_school_list(web):
    d = web.get("/api/schools").json()
    cu = next(s for s in d["schools"] if s["id"] == "cu")
    assert sum(cu["rules"].values()) == len(CU) == len(web.get("/api/schools/cu/rules").json())
    assert len(d["symptoms"]) == len(SYMPTOMS) == 11  # 화면의 시간표 칸 수


def test_report_and_reply(web):
    session, auth = str(uuid4()), ("a", "pw")
    body = {"session_id": session, "school": "ytus", "category": "규정 추가 요청", "question": "20231234 학점 규정 추가해 주세요"}
    number = web.post("/api/inquiries", json=body).json()["number"]
    mine = lambda s: web.get("/api/inquiries", headers={"X-Session-Id": s}).json()
    assert mine(session)[0]["number"] == number and "20231234" not in mine(session)[0]["question"] and mine(str(uuid4())) == []
    assert web.post("/api/inquiries", json=body | {"question": "   "}).status_code == 422
    url = f"/api/admin/inquiries/{mine(session)[0]['id']}/reply"
    assert web.post(url, json={"reply": "추가했습니다"}).status_code == 401
    assert web.post(url, json={"reply": "추가했습니다"}, auth=auth).status_code == 200
    assert web.post(url, json={"reply": "중복"}, auth=auth).status_code == 409
    assert mine(session)[0]["reply"] == "추가했습니다"
    assert web.get("/api/admin/summary", auth=auth).json()["inquiries"][0]["school"] == "영남신학대학교"


def test_old_tickets_are_migrated(tmp_path, monkeypatch):
    monkeypatch.setenv("CHATBOT_DB", str(tmp_path / "old.db"))
    with db.connect() as c:
        c.execute("INSERT INTO turns VALUES (7, 's', '2026-12-24 00:00:00', '질문', '답', 'needs_human', '[]', 'm', 1, 1, 0, 0, 0, 1, '')")
        c.execute("CREATE TABLE tickets (id INTEGER PRIMARY KEY, turn_id INTEGER, created_at TEXT, reply TEXT, replied_at TEXT)")
        c.execute("INSERT INTO tickets VALUES (3, 7, '2026-12-24 00:00:00', '답변', NULL)")
    [row] = db.rows("SELECT * FROM inquiries")
    assert (row["id"], row["session_id"], row["question"], row["reply"]) == (3, "s", "질문", "답변")
    assert not db.rows("SELECT 1 FROM sqlite_master WHERE name = 'tickets'")


def test_admin_user_is_checked_when_set(web, monkeypatch):
    monkeypatch.setenv("ADMIN_USER", "boss")
    codes = [web.get("/api/admin/summary", auth=a).status_code for a in (("boss", "pw"), ("other", "pw"), ("boss", "bad"))]
    assert codes == [200, 401, 401]


def test_admin_disabled_without_password(web, monkeypatch):
    monkeypatch.delenv("ADMIN_PASSWORD")
    assert web.get("/admin", auth=("a", "")).status_code == 503


def test_judge_rejects_wrong_fact_count():
    case = {"question": "q", "facts": ["a", "b"]}
    client = fake_claude({"reason": "", "facts": [True], "grounded": True})
    with pytest.raises(RuntimeError):
        run_eval.judge(client, "claude-sonnet-5-6", case, chatbot.Reply("a", "answered", "m"))


@pytest.mark.parametrize("school, question, category", [
    ("cu", "드랍 언제까지 돼요", "수강포기"), ("yu", "수강철회 하고 싶어요", "수강포기"), ("kmu", "꽉 찼는데 증원 되나요", "정원초과"),
    ("gknu", "겹쳐도 되나요", "시간중복"), ("wise", "제대로 된 건지 조회하고 싶어요", "신청확인"), ("knu", "다시 듣고 싶은데 성적 기준이요", "재수강")])
def test_search_understands_student_words(school, question, category):
    name = find(school)["name"]
    assert SearchIndex([r for r in RECORDS if r["school"] == name]).search(question, 1)[0]["category"] == category
