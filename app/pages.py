"""링크 미리보기(og 태그)가 필요한 화면. 카카오톡 같은 앱은 주소의 # 뒤를 볼 수 없어 공유용 주소를 따로 둔다."""
from html import escape

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse

from app import schools, service
from app.db import ROOT
from app.settings import ai_notice, origin

router = APIRouter()
STATIC = ROOT / "app" / "static"


def page(name: str, request: Request) -> HTMLResponse:
    return HTMLResponse((STATIC / name).read_text("utf-8").replace("{{origin}}", escape(origin(request))).replace("{{ai}}", escape(ai_notice())))


@router.get("/")
def home(request: Request):
    return page("index.html", request)


@router.get("/schedule")
def schedule(request: Request):
    return page("schedule.html", request)


@router.get("/privacy")
def privacy(request: Request):
    return page("privacy.html", request)


@router.get("/s/{school_id}")
@router.get("/s/{school_id}/{slug}")
def share(request: Request, school_id: str, slug: str = ""):
    """미리보기 정보를 주고 바로 실제 화면으로 넘긴다."""
    school = next((s for s in schools.all_schools() if s["id"] == school_id), None)
    symptom = next((k for k, v in schools.SLUGS.items() if v == slug), None)
    if not school or (slug and not symptom):
        raise HTTPException(404, "없는 주소입니다.")
    title, text = f"{school['name']} 수강신청, 어디서 막혔나요?", "막힌 이유와 해결 방법을 학교 규정으로 찾아보세요."
    if symptom:
        title = f"{school['name']}: {schools.SYMPTOMS[symptom]}"
        found = [r["answer"] for r in service.rules(school) if r["category"] == symptom]
        text = found[0] if found else "이 항목은 아직 확인하지 못했습니다. 학교에 보낼 문의글을 만들어 드립니다."
    text = text if len(text) <= 100 else text[:99] + "…"
    base, target = escape(origin(request)), escape(f"/#{school_id}" + (f"/{slug}" if slug else ""))
    return HTMLResponse(f"""<!DOCTYPE html>
<html lang="ko"><head><meta charset="utf-8"><title>{escape(title)}</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta property="og:title" content="{escape(title)}"><meta property="og:description" content="{escape(text)}">
<meta property="og:image" content="{base}/assets/og.png"><meta property="og:image:width" content="1200"><meta property="og:image:height" content="630">
<meta property="og:type" content="website"><meta property="og:url" content="{escape(str(base))}{escape(request.url.path)}">
<meta http-equiv="refresh" content="0;url={target}"></head>
<body><p><a href="{target}">{escape(title)}</a></p></body></html>""")
