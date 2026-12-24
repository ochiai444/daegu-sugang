import asyncio
import json
import logging
import os
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID

import anthropic
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, Response
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app import board, chatbot, db, gemini, guard, notify, pages, schools, service, tools, watch
from app.community import router, school_or_404
from app.settings import ai_provider, chat_ready, on_vercel
from scripts.import_records import sync

log = logging.getLogger("uvicorn.error")
STATIC = Path(__file__).parent / "static"


def chores() -> dict:
    guard.purge()
    result = watch.run() if os.environ.get("WATCH", "1") == "1" and watch.due() else {"checked": 0}
    return {**result, "mailed": notify.send_digest()}


@asynccontextmanager
async def lifespan(_):
    """시작할 때와 그 뒤 매일: 보관 기간이 지난 기록을 지우고, 7일마다 출처 페이지의 변경을 확인한다."""
    guard.check_settings()
    service.schedules()
    service.past_schedules()
    await asyncio.to_thread(sync)
    if on_vercel():  # 요청이 없으면 멈추므로 정기 작업은 Vercel Cron이 /api/cron으로 시작한다
        yield
        return

    async def daily():
        while True:
            try:
                await asyncio.to_thread(chores)
            except Exception:
                log.exception("정기 작업 실패")
            await asyncio.sleep(86_400)
    task = asyncio.create_task(daily())
    yield
    task.cancel()


app = FastAPI(title="대구경북 수강신청 길잡이", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
app.middleware("http")(guard.protect)
app.mount("/assets", StaticFiles(directory=STATIC / "assets"))
app.include_router(router)
app.include_router(pages.router)
basic = HTTPBasic()


def admin(request: Request, cred: Annotated[HTTPBasicCredentials, Depends(basic)]):
    if problem := guard.admin_problem():
        raise HTTPException(503, problem)
    password = os.environ["ADMIN_PASSWORD"]
    guard.login_limit.check(guard.ip(request), add=False)
    user = os.environ.get("ADMIN_USER") or cred.username  # 설정하지 않으면 아이디는 검사하지 않는다
    user_ok = secrets.compare_digest(cred.username.encode(), user.encode())
    password_ok = secrets.compare_digest(cred.password.encode(), password.encode())
    if not (user_ok and password_ok):
        guard.login_limit.add(guard.ip(request))
        raise HTTPException(401, "아이디나 비밀번호가 틀렸습니다.", {"WWW-Authenticate": "Basic"})


class ChatIn(BaseModel):
    session_id: UUID
    school: str
    question: str = Field(min_length=1, max_length=1000)


class SearchIn(BaseModel):
    school: str
    query: str = Field(min_length=1, max_length=1000)


class InquiryIn(BaseModel):
    session_id: UUID
    school: str
    category: Literal["규정 추가 요청", "틀린 정보 제보", "기타"]
    question: str = Field(min_length=1, max_length=3000)


class ReplyIn(BaseModel):
    reply: str = Field(min_length=1, max_length=3000)


@app.get("/api/schools")
def school_list():
    return {"name": os.environ.get("SITE_NAME", "대구경북 수강신청 길잡이"), "symptoms": schools.SYMPTOMS, "slugs": schools.SLUGS, "chat": chat_ready(), "ai": "Google Gemini" if ai_provider() == "gemini" else "Anthropic Claude",
            "schools": service.school_list()}


@app.get("/api/schools/{school_id}/rules")
def school_rules(school_id: str):
    return [{k: r[k] for k in service.PUBLIC} for r in service.rules(school_or_404(school_id))]


@app.get("/api/schools/{school_id}/tools")
def school_tools(school_id: str):
    return tools.for_school(school_or_404(school_id))


@app.get("/api/schools/{school_id}/calendar.ics")
def school_calendar(school_id: str):
    school = school_or_404(school_id)
    events = [e for e in service.schedules() if e["school"] == school["name"]]
    return Response(tools.calendar(school, events), media_type="text/calendar; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="sugang-{school_id}.ics"'})


class CreditsIn(BaseModel):
    school: str
    group: int = Field(ge=0)
    gpa: float | None = Field(None, ge=0, le=4.5)
    earned: int | None = Field(None, ge=0, le=30)
    failed: bool = False
    warned: bool = False


@app.post("/api/credits", dependencies=[Depends(guard.limited(guard.search_limit))])  # 평점은 저장하지 않고 접속 로그에도 남기지 않는다
def credits(body: CreditsIn):
    plan = tools.for_school(school_or_404(body.school))["credits"]
    if not plan or body.group >= len(plan["groups"]):
        raise HTTPException(404, "이 학교의 학점 기준은 아직 확인하지 못했습니다.")
    return tools.credits(plan, body.group, body.gpa, body.earned, body.failed, body.warned)


@app.post("/api/search", dependencies=[Depends(guard.limited(guard.search_limit))])  # 질문이 접속 로그에 남지 않도록 POST로 받는다
def search(body: SearchIn):
    try:
        return service.search(school_or_404(body.school), body.query)
    except service.NoRecords:
        return []


@app.post("/api/chat", dependencies=[Depends(guard.limited(guard.chat_limit))])
def chat(body: ChatIn):
    question = body.question.strip()
    if not question:
        raise HTTPException(422, "질문을 입력해 주세요.")
    guard.check_budget()
    try:
        turn_id, reply = service.respond(str(body.session_id), school_or_404(body.school), question)
    except service.NoRecords as e:
        raise HTTPException(409, str(e))
    except anthropic.AuthenticationError:
        log.exception("Claude API 인증 실패")
        raise HTTPException(503, "챗봇 설정에 문제가 있습니다.")
    except anthropic.RateLimitError:
        raise HTTPException(503, "문의가 많아 답변이 지연되고 있습니다. 잠시 후 다시 시도해 주세요.")
    except gemini.GeminiError as e:
        log.error("%s", e)
        if e.status == 429:
            raise HTTPException(503, "문의가 많아 답변이 지연되고 있습니다. 잠시 후 다시 시도해 주세요.")
        raise HTTPException(502, "답변을 만들지 못했습니다. 잠시 후 다시 시도해 주세요.")
    except (anthropic.AnthropicError, json.JSONDecodeError):
        log.exception("Claude API 호출 실패")
        raise HTTPException(502, "답변을 만들지 못했습니다. 잠시 후 다시 시도해 주세요.")
    return {"turn_id": turn_id, "answer": reply.answer, "status": reply.status,
            "sources": [{k: s[k] for k in service.PUBLIC} for s in reply.sources]}


@app.post("/api/inquiries", dependencies=[Depends(guard.limited(guard.inquiry_limit))])
def create_inquiry(body: InquiryIn):
    if len(body.question.strip()) < 5:
        raise HTTPException(422, "내용을 5자 이상 입력해 주세요.")
    return {"number": service.submit(str(body.session_id), school_or_404(body.school), body.category, body.question.strip())}


@app.get("/api/inquiries")
def my_inquiries(x_session_id: Annotated[UUID, Header()]):
    return service.inquiries("session_id = ? ORDER BY id DESC", (str(x_session_id),))


@app.delete("/api/me")
def forget_me(x_session_id: Annotated[UUID, Header()]):
    guard.forget(str(x_session_id))
    return {"ok": True}


@app.get("/api/cron")
def cron(authorization: Annotated[str, Header()] = ""):
    """하루 한 번 Vercel Cron이 부른다. 두 번 불려도 결과가 같다."""
    secret = os.environ.get("CRON_SECRET")
    if not secret or not secrets.compare_digest(authorization.encode(), f"Bearer {secret}".encode()):
        raise HTTPException(401, "권한이 없습니다.")
    return chores()


@app.get("/board")
def board_page():
    return FileResponse(STATIC / "board.html")


@app.get("/admin", dependencies=[Depends(admin)])
def admin_page():
    return FileResponse(STATIC / "admin.html")


@app.get("/api/admin/summary", dependencies=[Depends(admin)])
def summary():
    return {
        "mode": "demo" if chatbot.is_demo() else chatbot.model_name(),
        "records": db.rows("SELECT count(*) n FROM records")[0]["n"],
        "totals": service.usage_totals(), "daily_budget": guard.daily_budget(),
        "inquiries": service.inquiries("1 ORDER BY reply IS NOT NULL, id DESC LIMIT 200"),
        "turns": db.rows("SELECT * FROM turns WHERE session_id != '' ORDER BY id DESC LIMIT 50"),
        "users": db.rows("SELECT count(*) n, coalesce(sum(verified), 0) verified FROM users")[0],
        "reported": board.reported(), "feedback": service.feedback_summary(), "sources": watch.status(),
    }


@app.post("/api/admin/inquiries/{inquiry_id}/reply", dependencies=[Depends(admin)])
def reply_inquiry(inquiry_id: int, body: ReplyIn):
    with db.connect() as c:
        changed = c.execute("UPDATE inquiries SET reply = ?, replied_at = datetime('now') "
                            "WHERE id = ? AND reply IS NULL", (body.reply, inquiry_id)).rowcount
        if not changed:
            raise HTTPException(409, "없는 제보이거나 이미 답변했습니다.")
    return {"ok": True}


class ModerateIn(BaseModel):
    kind: Literal["post", "comment"]
    id: int
    action: Literal["hide", "restore", "delete", "ban"]


@app.post("/api/admin/moderate", dependencies=[Depends(admin)])
def moderate(body: ModerateIn):
    if not board.moderate(body.kind, body.id, body.action):
        raise HTTPException(404, "이미 지워진 글입니다.")
    return {"ok": True}


class SourceIn(BaseModel):
    url: str = Field(max_length=2000)


@app.post("/api/admin/sources/accept", dependencies=[Depends(admin)])
def accept_source(body: SourceIn):
    if not watch.accept(body.url):
        raise HTTPException(404, "없는 출처입니다.")
    return {"ok": True}
