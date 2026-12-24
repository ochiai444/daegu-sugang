import json
from datetime import date

import pytest

from app import service, tools
from app.schools import SLUGS, SYMPTOMS, all_schools, find
from tests.test_app import RECORDS, web  # noqa: F401


def calc(school, group, gpa=None, earned=None, failed=False, warned=False):
    plan = tools.for_school(find(school))["credits"]
    i = next(i for i, g in enumerate(plan["groups"]) if group in g["name"])
    return tools.credits(plan, i, gpa, earned, failed, warned)["max"]


@pytest.mark.parametrize("args, expected", [
    (("cu", "130"), 19), (("cu", "130", 4.0), 22), (("cu", "130", 3.99), 19), (("cu", "120", 1.4), 14), (("cu", "120", None, None, False, True), 14),
    (("knu", "150", 3.7), 24), (("knu", "의학", 4.3), 24), (("knu", "125", 3.69), 17),
    (("kmu", "일반", 4.25), 21), (("kmu", "의예과", 4.5), 21), (("daegu", "일반학과 (2007", 4.2, 15), 19), (("daegu", "일반학과 (2007", 4.2, 16), 22),
    (("daegu", "일반학과 (2007", 4.2, 18, True), 19), (("kiu", "간호", 4.2, 15), 22), (("kumoh", "일반", 4.3), 21), (("kumoh", "복수", 4.5), 21),
    (("gknu", "150학점", None, None, False, True), 18), (("gknu", "120학점", None, None, False, True), 15), (("postech", "2011", 3.4), None),
    (("postech", "2011", 3.4, None, True), 22), (("postech", "2011", None, None, False, True), 15), (("dgist", "2020", 4.5), 21),
    (("wise", "일반", 4.0, 15), 21), (("wise", "한의", 4.0, 19), 24), (("wise", "한의", 4.0, 20), 27), (("ikw", "전체", 4.0, 15), 24),
    (("sgu", "전체", 4.0, 17), 18), (("dgau", "전체", 4.3), 20), (("yu", "대부분의 학과 (2022", 3.75, 15), 20), (("yu", "약학", 4.5, 20), 21),
])
def test_credit_limits(args, expected):
    assert calc(*args) == expected


def test_missing_input_is_explained():
    plan = tools.for_school(find("sgu"))["credits"]
    assert "평점을 넣으면" in tools.credits(plan, 0, None, None, False, False)["why"][-1]
    r = tools.credits(plan, 0, 4.2, None, False, False)
    assert r["max"] == 21 and "18학점 이상 이수했을 때" in r["why"][-1]
    assert "확인하지 못했습니다" in tools.credits(plan, 0, 4.2, 18, False, True)["why"][-1]


def test_tool_sources_match_the_rules():
    sources = {}
    for r in RECORDS:
        sources.setdefault(r["school"], set()).add(r["source"])
    data = json.loads((tools.ROOT / "data" / "tools.json").read_text("utf-8"))["schools"]
    assert set(data) <= {s["id"] for s in all_schools()}
    for sid, mine in data.items():
        for item in [*mine.get("checklist", []), *([mine["credits"]] if "credits" in mine else [])]:
            assert item["source"] in sources[find(sid)["name"]]
    # 최대 학점 규정이 있는 학교는 모두 계산할 수 있고, 규정에 적힌 숫자와 어긋나지 않는다
    for r in RECORDS:
        if r["category"] == "학점초과" and "최대 몇 학점" in r["question"]:
            for g in data[find(r["school"])["id"]]["credits"]["groups"]:
                assert f"{g['max']}학점" in r["answer"], (r["school"], g)


def test_slugs():
    assert set(SLUGS) == set(SYMPTOMS) and len(set(SLUGS.values())) == len(SLUGS)


def test_calendar(web, monkeypatch):
    r = web.get("/api/schools/kumoh/calendar.ics")
    assert r.headers["content-type"].startswith("text/calendar") and "attachment" in r.headers["content-disposition"]
    raw = r.content
    assert all(len(line) <= 75 for line in raw.split(b"\r\n")) and b"\n" not in raw.replace(b"\r\n", b"")
    text = raw.decode().replace("\r\n ", "")
    events = [e for e in service.schedules() if e["school"] == "국립금오공과대학교" and date.fromisoformat(e["end"]) >= date.today()]
    assert text.count("BEGIN:VEVENT") == text.count("END:VEVENT") == len(events)
    if any(e["start"] == "2027-02-11" for e in events):
        assert "DTSTART;VALUE=DATE:20270211" in text and "DTEND;VALUE=DATE:20270213" in text and "(1·4학년)" in text
    old = [{**events[0], "start": "2020-01-01", "end": "2020-01-02"}] if events else []
    assert "VEVENT" not in tools.calendar(find("kumoh"), old)


def test_credits_api(web):
    ask = lambda **k: web.post("/api/credits", json={"school": "knu", "group": 0} | k)
    assert ask(gpa=4.0).json()["max"] == 20
    assert ask(gpa=5).status_code == 422 and ask(group=99).status_code == 404 and ask(school="dnue").status_code == 404
    assert web.get("/api/schools/ytus/tools").json()["credits"] is None and web.get("/api/schools/ytus/tools").json()["checklist"]
