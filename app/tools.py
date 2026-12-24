"""최대 학점 계산, 전날 체크리스트, 캘린더 파일. 학교별 내용은 data/tools.json에 출처와 함께 둔다."""
import hashlib
import json
from datetime import date, datetime, timedelta, timezone
from functools import cache

from app.db import ROOT


@cache
def _all() -> dict:
    return json.loads((ROOT / "data" / "tools.json").read_text("utf-8"))


def for_school(school: dict) -> dict:
    """화면에 필요한 내용. 확인된 학점 기준이 없으면 credits가 None이다."""
    mine, common = _all()["schools"].get(school["id"], {}), _all()["common"]
    return {"credits": mine.get("credits"), "checklist": [*mine.get("checklist", []), *common]}


def credits(plan: dict, group: int, gpa: float | None, earned: int | None, failed: bool, warned: bool) -> dict:
    """최대 신청학점과 그렇게 계산한 이유. 입력이 모자라면 추측하지 않고 조건을 알려준다."""
    g = plan["groups"][group]
    base, why = g["max"], [f"{g['name']}: 기본 {g['max']}학점"]
    penalty, bonus = plan.get("penalty"), plan.get("bonus")
    low = bool(penalty and penalty.get("gpa") and gpa is not None and gpa < penalty["gpa"])
    if warned or low:
        if not penalty:
            return {"max": base, "why": why + ["학사경고를 받았을 때의 제한은 확인하지 못했습니다. 학교에 확인해 주세요."]}
        value = min(base, penalty["to"]) if "to" in penalty else base - penalty["minus"]
        return {"max": value, "why": why + [penalty["text"]]}
    if not bonus:
        return {"max": base, "why": why}
    if g.get("bonus") is False:
        return {"max": base, "why": why + ["이 학과나 구분은 성적우수 추가학점 대상이 아닙니다."]}
    need = g.get("min_earned", bonus.get("min_earned"))
    if gpa is None:
        return {"max": base, "why": why + [f"직전 학기 평점을 넣으면 추가학점까지 계산합니다. 기준은 {bonus['gpa']} 이상입니다."]}
    if gpa < bonus["gpa"]:
        return {"max": base, "why": why + [f"추가학점 기준인 평점 {bonus['gpa']}보다 낮아 기본 학점까지입니다."]}
    if bonus.get("no_f") and failed:
        return {"max": base, "why": why + ["평점은 충족하지만 직전 학기에 F가 있어 추가학점을 받을 수 없습니다."]}
    if need and earned is not None and earned < need:
        return {"max": base, "why": why + [f"평점은 충족하지만 직전 학기 이수학점이 {need}학점보다 적어 추가학점을 받을 수 없습니다."]}
    unsure = [f"직전 학기에 {need}학점 이상 이수했을 때의 결과입니다."] if need and earned is None else []
    if bonus.get("unlimited"):
        return {"max": None, "why": why + [bonus["text"]] + unsure}
    value = min(base + bonus["add"], bonus.get("cap", 99))
    return {"max": value, "why": why + [f"평점 {bonus['gpa']} 이상: {value - base}학점 추가"] + unsure}


def _fold(line: str) -> str:
    """RFC 5545: 한 줄은 75바이트까지. 한글이 중간에 잘리지 않게 나눈다."""
    out, size = "", 0
    for ch in line:
        n = len(ch.encode())
        if size + n > 73:
            out, size = out + "\r\n ", 1
        out, size = out + ch, size + n
    return out


def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def calendar(school: dict, events: list[dict]) -> str:
    """끝나지 않은 일정을 하루 종일 일정으로 담고, 시작 전날 저녁 8시에 알린다."""
    today = datetime.now(timezone(timedelta(hours=9))).date()
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//sugang-guide//KO", "CALSCALE:GREGORIAN", "METHOD:PUBLISH"]
    for e in events:
        start, end = date.fromisoformat(e["start"]), date.fromisoformat(e["end"])
        if end < today:
            continue
        name = f"{school['name']} {e['kind']}" + (f" ({e['target']})" if e["target"] else "")
        uid = hashlib.sha256(f"{school['id']}|{e['kind']}|{e['target']}|{e['start']}".encode()).hexdigest()[:24]
        lines += ["BEGIN:VEVENT", f"UID:{uid}@sugang-guide", f"DTSTAMP:{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}",
                  f"DTSTART;VALUE=DATE:{start:%Y%m%d}", f"DTEND;VALUE=DATE:{end + timedelta(days=1):%Y%m%d}",
                  f"SUMMARY:{_escape(name)}",
                  f"DESCRIPTION:{_escape(f'시작 시각과 변경 여부를 학사공지에서 꼭 확인하세요.' + chr(10) + e['basis'] + chr(10) + e['source'])}",
                  f"URL:{e['source']}", "TRANSP:TRANSPARENT", "BEGIN:VALARM", "ACTION:DISPLAY",
                  f"DESCRIPTION:{_escape('내일 ' + name)}", "TRIGGER:-PT4H", "END:VALARM", "END:VEVENT"]
    return "\r\n".join(map(_fold, [*lines, "END:VCALENDAR"])) + "\r\n"
