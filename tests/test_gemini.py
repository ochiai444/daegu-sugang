import json

import httpx2
import pytest

from app import chatbot, gemini, settings
from app.pricing import cost
from app.search import SearchIndex
from tests.test_app import CU, OVER, web  # noqa: F401

GOOD = {"status": "answered", "answer": "19학점입니다.", "source_ids": [OVER, 999]}


@pytest.fixture
def google(monkeypatch):
    """요청을 붙잡고 정해 둔 응답을 차례로 돌려준다."""
    calls, replies = [], []

    def post(url, json, headers, timeout):
        calls.append((json, headers))
        r = replies.pop(0) if replies else (200, GOOD)
        if isinstance(r, Exception):
            raise r
        status, body = r
        if status != 200:
            return httpx2.Response(status, json={"error": {"message": body}})
        return httpx2.Response(200, json=wrap(body) if "steps" not in body and "status" not in body or "answer" in body else body)
    monkeypatch.setattr(gemini.httpx2, "post", post)
    monkeypatch.setattr(gemini.time, "sleep", lambda s: None)
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    for k in ("LLM_PROVIDER", "CHATBOT_MODEL", "CHATBOT_MODE"):
        monkeypatch.delenv(k, raising=False)
    return calls, replies


def wrap(data):
    return {"status": "completed", "steps": [{"type": "thought", "content": []}, {"type": "model_output", "content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False)}]}],
            "usage": {"total_input_tokens": 1000, "total_cached_tokens": 400, "total_output_tokens": 100, "total_thought_tokens": 50}}


def ask(**kw):
    return chatbot.ask("최대 몇 학점?", SearchIndex(CU), [{"question": "안녕", "answer": "네"}], school="대구가톨릭대학교", **kw)


def test_request_and_cost(google):
    calls, _ = google
    r = ask()
    body, headers = calls[0]
    assert (body["model"], body["store"]) == ("gemini-3.5-flash-lite", False) and headers["x-goog-api-key"] == "test-key"
    assert [s["type"] for s in body["input"]] == ["user_input", "model_output", "user_input"] and "대구가톨릭대학교" in body["input"][-1]["content"]
    assert r.answer == "19학점입니다." and [s["id"] for s in r.sources] == [OVER]
    assert r.usage.cost_usd == pytest.approx(cost("gemini-3.5-flash-lite", 600, 150, 400))


@pytest.mark.parametrize("body", [{"status": "incomplete", "steps": []}, {"status": "completed", "steps": []}, {"status": "failed", "steps": []}])
def test_unusable_reply_goes_to_school(google, body):
    google[1].append((200, body))
    assert ask().status == "needs_human"


def test_unknown_status_is_not_trusted(google):
    google[1].append((200, GOOD | {"status": "sure"}))
    assert ask().answer == chatbot.HANDOFF


def test_backup_model_only_for_temporary_errors(google):
    calls, replies = google
    replies += [(503, "busy")]
    r = ask()
    assert [c[0]["model"] for c in calls] == ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"] and r.model == "gemini-3.1-flash-lite"
    assert r.usage.cost_usd > 0
    replies += [(400, "bad key")]
    with pytest.raises(gemini.GeminiError):
        ask()
    assert len(calls) == 3
    replies += [httpx2.ConnectError("x"), httpx2.ReadTimeout("x")]
    with pytest.raises(gemini.GeminiError):
        ask()
    assert len(calls) == 5


def test_evaluation_never_switches_model(google):
    calls, replies = google
    replies += [(429, "slow down"), (429, "slow down")]
    assert ask(retries=3).model == "gemini-3.5-flash-lite" and len(calls) == 3


def test_web_messages(web, google, monkeypatch):
    monkeypatch.delenv("CHATBOT_MODE", raising=False)
    body = {"session_id": "00000000-0000-4000-8000-000000000001", "school": "cu", "question": "20231234 최대 몇 학점?"}
    assert web.post("/api/chat", json=body).json()["answer"] == "19학점입니다."
    assert "20231234" not in json.dumps(google[0], ensure_ascii=False)
    google[1].extend([(429, "quota"), (429, "quota")])
    r = web.post("/api/chat", json=body)
    assert r.status_code == 503 and "quota" not in r.text
    assert web.get("/api/schools").json()["ai"] == "Google Gemini"


def test_privacy_text_matches_provider(web, google, monkeypatch):
    free = web.get("/privacy").text
    assert "무료 요금제" in free and "사람이 검토" in free and "{{" not in free
    monkeypatch.setenv("GEMINI_PAID", "1")
    assert "사람이 검토" not in web.get("/privacy").text
    monkeypatch.setenv("LLM_PROVIDER", "claude")
    assert "Anthropic" in web.get("/privacy").text and settings.ai_provider() == "claude"
