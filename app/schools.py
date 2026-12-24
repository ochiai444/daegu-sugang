"""대구·경북 4년제 대학 목록과 막힌 이유 분류."""
import json
from functools import cache

from app.db import ROOT

# 화면의 시간표 칸과 규정 CSV의 '분류' 열이 이 이름을 쓴다
SYMPTOMS = {
    "정원초과": "과목 정원이 찼어요", "학점초과": "신청 가능 학점을 넘었어요", "최소학점": "최소 학점을 못 채웠어요",
    "재수강": "재수강이 안 돼요", "시간중복": "시간이 겹친대요", "신청기간": "신청 기간을 놓쳤어요",
    "폐강": "과목이 폐강됐어요", "수강제한": "학년·학과·선수과목에 막혔어요", "재신청대기": "뺀 과목이 바로 안 잡혀요",
    "수강포기": "듣던 과목을 빼고 싶어요", "신청확인": "신청됐는지 모르겠어요",
}


# 학생들이 실제로 쓰는 말. 질문에 들어 있으면(띄어쓰기 무시) 그 분류의 규정을 먼저 보여준다
KEYWORDS = {
    "정원초과": ("정원", "자리", "증원", "꽉찼", "풀방", "대기걸", "인원초과"), "학점초과": ("몇학점까지들", "몇학점까지신청", "최대학점", "이월", "세이브"),
    "최소학점": ("최소", "적게들"), "재수강": ("재수강", "재이수", "다시듣", "다시들"), "시간중복": ("겹치", "겹쳐", "겹침", "시간중복"),
    "신청기간": ("기간놓", "못했", "정정기간", "늦게"), "폐강": ("폐강", "없어졌"), "수강제한": ("로그인", "타과", "선수과목", "정원이0", "0명"),
    "재신청대기": ("여석", "바로안", "뺐는데"), "수강포기": ("수강포기", "수강취소", "수강철회", "드랍", "드롭", "빼고싶"),
    "신청확인": ("조회", "된건지", "된거죠", "신청됐는지"),
}
BOOST = 4.0  # 흔한 두 글자 단어 두어 개가 겹친 정도의 점수

# 공유 링크에 쓰는 짧은 이름. 이미 퍼진 링크가 깨지므로 바꾸지 않는다. 예: /#knu/full
SLUGS = {
    "정원초과": "full", "학점초과": "max", "최소학점": "min", "재수강": "retake", "시간중복": "overlap", "신청기간": "period",
    "폐강": "closed", "수강제한": "blocked", "재신청대기": "wait", "수강포기": "drop", "신청확인": "check",
}


@cache
def all_schools() -> list[dict]:
    return json.loads((ROOT / "data" / "schools.json").read_text("utf-8"))


def _key(text: str) -> str:
    return text.lower().replace(" ", "").replace("국립", "").replace("대학교", "대")


def find(text: str) -> dict | None:
    """id, 정식 이름, 줄임말로 학교를 찾는다. 하나로 정해지지 않으면 None."""
    k = _key(text)
    for s in all_schools():
        if text == s["id"] or k in {_key(n) for n in (s["name"], *s["aliases"])}:
            return s
    partial = [s for s in all_schools() if k and k in _key(s["name"])]
    return partial[0] if len(partial) == 1 else None
