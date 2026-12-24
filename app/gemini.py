"""Google Gemini API (Interactions API) 연결. 문서: https://ai.google.dev/gemini-api/docs/text-generation"""
import json
import os
import time

import httpx2

from app.pricing import Usage, cost

URL = "https://generativelanguage.googleapis.com/v1beta/interactions"
RETRY = {408, 429, 500, 502, 503, 504}


class GeminiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(f"Gemini {status}: {message}")
        self.status = status


def _post(body: dict, retries: int, timeout: float) -> dict:
    headers = {"x-goog-api-key": os.environ.get("GEMINI_API_KEY", ""), "Api-Revision": "2026-05-20"}
    for attempt in range(retries + 1):
        try:
            r = httpx2.post(URL, json=body, headers=headers, timeout=timeout)
        except httpx2.HTTPError as e:
            status, message = 503, type(e).__name__
        else:
            if r.status_code == 200:
                return r.json()
            try:
                message = r.json()["error"]["message"]
            except (ValueError, KeyError, TypeError):
                message = r.text
            status = r.status_code
        if status not in RETRY or attempt == retries:
            raise GeminiError(status, message[:300])
        time.sleep(min(2 ** (attempt + 1), 30))


def ask_json(model: str, system: str, steps: list[dict], schema: dict, *, level: str = "low", retries: int = 0, timeout: float = 15) -> tuple[dict | None, Usage]:
    """스키마에 맞는 JSON 답변. 끝까지 만들지 못했거나 거절되면 None."""
    r = _post({
        "model": model, "system_instruction": system, "input": steps,
        "store": False,  # Google 서버에 대화를 저장하지 않는다
        "generation_config": {"thinking_level": level},
        "response_format": {"type": "text", "mime_type": "application/json", "schema": schema},
    }, retries, timeout)
    u = r.get("usage") or {}
    cached = u.get("total_cached_tokens") or 0
    fresh = (u.get("total_input_tokens") or 0) - cached
    out = (u.get("total_output_tokens") or 0) + (u.get("total_thought_tokens") or 0)  # 생각 토큰도 출력 요금이다
    usage = Usage(fresh, out, cached, 0, cost(model, fresh, out, cached))
    if r.get("status") != "completed":
        return None, usage
    text = "".join(c.get("text", "") for s in r.get("steps", []) if s.get("type") == "model_output"
                   for c in s.get("content", []) if c.get("type") == "text")
    try:
        data = json.loads(text)
    except ValueError:
        return None, usage
    return (data if isinstance(data, dict) and all(k in data for k in schema["required"]) else None), usage
