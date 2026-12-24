"""웹, CLI, MCP가 함께 쓰는 기능."""
import csv
import json
from collections import Counter, defaultdict
from datetime import date
from functools import cache

from app import chatbot, db, schools
from app.privacy import mask
from app.search import SearchIndex

HISTORY_TURNS = 5
PUBLIC = ("id", "category", "question", "answer", "answered_on", "source")


class NoRecords(Exception):
    """아직 확인된 규정이 없는 학교"""


def rules(school: dict) -> list[dict]:
    return db.rows("SELECT * FROM records WHERE school = ? ORDER BY id", (school["name"],))


def _read_schedule(name: str) -> list[dict]:
    """잘못된 행이 있으면 서버가 시작될 때 바로 드러난다."""
    out = []
    with open(db.ROOT / "data" / name, encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            start, end = date.fromisoformat(r["시작"]), date.fromisoformat(r["끝"])
            found = schools.find(r["학교"])
            if not found or end < start or not r["출처"].startswith("https://"):
                raise ValueError(f"{name}의 잘못된 일정: {r}")
            out.append({"school": found["name"], "kind": r["종류"], "target": r["대상"], "start": r["시작"],
                        "end": r["끝"], "basis": r["기준"], "source": r["출처"]})
    return sorted(out, key=lambda s: (s["start"], s["end"]))


@cache
def schedules() -> list[dict]:
    """다가오는 수강신청 일정"""
    return _read_schedule("schedules.csv")


@cache
def past_schedules() -> list[dict]:
    """새 일정이 아직 없는 학교의 지난 학기 일정. 시기를 짐작하는 참고용으로만 보여준다."""
    return _read_schedule("past_schedules.csv")


def feedback_summary() -> list[dict]:
    return db.rows("""SELECT school, category, question, sum(solved) solved, count(*) - sum(solved) unsolved, max(created_at) last
        FROM feedback GROUP BY school, question ORDER BY unsolved DESC, count(*) DESC LIMIT 50""")


def school_list() -> list[dict]:
    """학교마다 확인된 규정 수를 막힌 이유별로 붙인다."""
    counts = defaultdict(Counter)
    for r in db.rows("SELECT school, category FROM records"):
        counts[r["school"]][r["category"]] += 1
    return [{**s, "rules": dict(counts[s["name"]]), "schedule": [e for e in schedules() if e["school"] == s["name"]],
             "past": [e for e in past_schedules() if e["school"] == s["name"]]} for s in schools.all_schools()]


def load_index(school: dict) -> SearchIndex:
    index = SearchIndex(rules(school))
    if not index.records:
        raise NoRecords(f"{school['name']}의 수강신청 규정은 아직 확인하지 못했습니다. 공식 홈페이지를 확인해 주세요: {school['url']}")
    return index


def search(school: dict, query: str, limit: int = 5) -> list[dict]:
    """API를 호출하지 않는다."""
    return [{k: r[k] for k in PUBLIC} for r in load_index(school).search(query, limit)]


def respond(session: str, school: dict, question: str) -> tuple[int, chatbot.Reply]:
    """질문을 가린 뒤 답하고 토큰 사용량과 함께 저장한다."""
    question = mask(question)
    index = load_index(school)
    history = db.rows("SELECT question, answer FROM turns WHERE session_id = ? AND school = ? ORDER BY id DESC LIMIT ?",
                      (session, school["name"], HISTORY_TURNS))[::-1]
    reply = chatbot.ask(question, index, history, school=school["name"])
    u = reply.usage
    turn_id = db.insert("turns", {
        "session_id": session, "school": school["name"], "question": question, "answer": reply.answer,
        "status": reply.status, "source_ids": json.dumps([s["id"] for s in reply.sources]), "model": reply.model,
        "input_tokens": u.input_tokens, "output_tokens": u.output_tokens,
        "cache_read_tokens": u.cache_read_tokens, "cache_write_tokens": u.cache_write_tokens,
        "cost_usd": u.cost_usd, "latency_ms": reply.latency_ms})
    return turn_id, reply


def usage_totals() -> dict:
    return db.rows("""SELECT count(*) turns, coalesce(sum(status = 'answered'), 0) answered,
        coalesce(sum(input_tokens + cache_read_tokens + cache_write_tokens), 0) input_tokens,
        coalesce(sum(cache_read_tokens), 0) cache_read_tokens,
        coalesce(sum(output_tokens), 0) output_tokens, coalesce(sum(cost_usd), 0) cost_usd,
        coalesce(sum(cost_usd IS NULL), 0) unpriced,
        coalesce(round(avg(latency_ms)), 0) latency_ms FROM turns""")[0]


def receipt(row: dict) -> str:
    """제보 번호. 예: 2026-000012"""
    return f"{row['created_at'][:4]}-{row['id']:06d}"


def inquiries(where: str = "1", args=()) -> list[dict]:
    rows = db.rows(f"SELECT id, created_at, school, category, question, bot_answer, reply, replied_at "
                   f"FROM inquiries WHERE {where}", args)
    return [{"number": receipt(r), **r} for r in rows]


def open_requests() -> list[dict]:
    return inquiries("reply IS NULL ORDER BY id")


def submit(session: str, school: dict, category: str, question: str) -> str:
    row_id = db.insert("inquiries", {"session_id": session, "school": school["name"], "category": category,
                                     "question": mask(question)})
    return inquiries("id = ?", (row_id,))[0]["number"]
