"""회원, 게시판, 답변 평가 API"""
import random
import time
from typing import Annotated, Literal

from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, StringConstraints

from app import accounts, board, db, guard, mailer, schools, verify

router = APIRouter(prefix="/api")
COOKIE = "login"
Text = lambda low, high: Annotated[str, StringConstraints(strip_whitespace=True, min_length=low, max_length=high)]  # noqa: E731


def school_or_404(school_id: str) -> dict:
    for s in schools.all_schools():
        if s["id"] == school_id:
            return s
    raise HTTPException(404, "목록에 없는 학교입니다.")


def current(login: Annotated[str | None, Cookie()] = None) -> dict | None:
    return accounts.by_token(login)


def member(user: Annotated[dict | None, Depends(current)]) -> dict:
    if not user:
        raise HTTPException(401, "로그인이 필요합니다.")
    return user


Member = Annotated[dict, Depends(member)]


def writer(user: Member) -> dict:
    if verify.required() and not user["verified"]:
        raise HTTPException(403, "학교 이메일 인증을 마치면 글을 쓸 수 있습니다.")
    return user


Writer = Annotated[dict, Depends(writer)]


class LoginIn(BaseModel):
    school: str
    number: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[A-Za-z0-9]{5,12}$")]
    password: str = Field(min_length=1, max_length=100)
    confirm: str | None = Field(None, max_length=100)


class PasswordIn(BaseModel):
    password: str = Field(max_length=100)


class PostIn(BaseModel):
    category: Literal[board.CATEGORIES]
    title: Text(2, 80)
    body: Text(5, 5000)


class CommentIn(BaseModel):
    body: Text(1, 1000)


class ReportIn(BaseModel):
    kind: Literal["post", "comment"]
    id: int
    reason: Text(0, 200) = ""


class FeedbackIn(BaseModel):
    school: str
    record_id: int
    solved: bool


def public(user: dict | None) -> dict | None:
    return user and {"nickname": user["nickname"], "school": user["school"], "verified": bool(user["verified"])}


@router.get("/session")
def session(user: Annotated[dict | None, Depends(current)]):
    return {"user": public(user), "verification": verify.required()}


@router.post("/login")
def login(body: LoginIn, request: Request, response: Response):
    school, ip = school_or_404(body.school), guard.ip(request)
    key = accounts.number_hash(school, body.number)
    for limiter, who in ((guard.student_limit, ip), (guard.account_limit, key)):
        limiter.check(who, add=False)
    user = accounts.find(key)
    if user is None:
        if body.confirm is None:
            guard.signup_limit.check(ip)  # 가입된 학번을 알아내려고 반복 조회하는 것도 막는다
        if weak := accounts.weak_password(body.password, body.number):
            raise HTTPException(422, f"처음 쓰는 학번입니다. {weak}")
        if body.confirm is None:
            return {"status": "new"}
        if body.confirm != body.password:
            raise HTTPException(422, "두 비밀번호가 다릅니다.")
        guard.signup_limit.check(ip)
        user = accounts.create(school, key, body.password)
    if not accounts.check_password(body.password, user["pw_hash"]):
        guard.student_limit.add(ip)
        guard.account_limit.add(key)
        raise HTTPException(401, "비밀번호가 다릅니다.")
    if user["banned"]:
        raise HTTPException(403, "이용이 정지된 계정입니다.")
    response.set_cookie(COOKIE, accounts.open_session(user["id"]), max_age=accounts.SESSION_DAYS * 86_400,
                        httponly=True, samesite="lax", secure=guard.https(request))
    return {"status": "ok", "user": public(user)}


Code = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[0-9]{6}$")]


class EmailIn(BaseModel):
    email: str = Field(max_length=200)


class CodeIn(BaseModel):
    code: Code


class ResetIn(BaseModel):
    school: str
    number: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[A-Za-z0-9]{5,12}$")]
    email: str = Field(max_length=200)


class ResetConfirmIn(BaseModel):
    school: str
    number: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[A-Za-z0-9]{5,12}$")]
    code: Code
    password: str = Field(max_length=100)


def _address(raw: str, school: dict, request: Request) -> str:
    """주소를 확인하고 발송 횟수를 센다."""
    if not verify.available():
        raise HTTPException(503, "이메일 인증을 아직 준비하고 있습니다. 조금 뒤에 다시 이용해 주세요.")
    email = verify.normalize(raw, school)
    if not email:
        raise HTTPException(422, f"{school['name']} 이메일을 입력해 주세요. 사용할 수 있는 주소: @{', @'.join(school['email_domains'])}")
    for limiter, who in ((guard.mail_ip_limit, guard.ip(request)), (guard.mail_to_limit, email), (guard.mail_total_limit, "all")):
        limiter.check(who)
    return email


def _shown(code: str) -> dict:
    return {"ok": True, "test_code": code} if mailer.mode() == "test" else {"ok": True}


@router.post("/verify/send")
def send_code(body: EmailIn, user: Member, request: Request):
    if user["verified"]:
        raise HTTPException(409, "이미 인증을 마쳤습니다.")
    email = _address(body.email, school_or_404(user["school"]), request)
    if verify.owner(verify.email_hash(email)) not in (None, user["id"]):
        raise HTTPException(409, "이미 다른 계정에서 인증한 이메일입니다. 로그인 창의 '비밀번호를 잊었어요'를 이용해 주세요.")
    code = verify.issue(user["id"], "verify", email)
    if not verify.deliver(email, code):
        raise HTTPException(502, "메일을 보내지 못했습니다. 주소를 확인하고 잠시 후 다시 시도해 주세요.")
    return _shown(code)


@router.post("/verify/confirm", dependencies=[Depends(guard.limited(guard.code_limit))])
def confirm_code(body: CodeIn, user: Member):
    key = verify.redeem(user["id"], "verify", body.code)
    if not key:
        raise HTTPException(422, "인증번호가 틀렸거나 시간이 지났습니다. 5번 틀리면 새 번호를 받아야 합니다.")
    if not verify.mark(user["id"], key):
        raise HTTPException(409, "이미 다른 계정에서 인증한 이메일입니다.")
    return {"user": public({**user, "verified": 1})}


@router.post("/reset/send")
def send_reset(body: ResetIn, request: Request):
    """가입 여부나 이메일이 맞는지 응답으로 드러내지 않는다."""
    school = school_or_404(body.school)
    email = _address(body.email, school, request)
    user = accounts.find(accounts.number_hash(school, body.number))
    if not user or user["banned"] or not verify.can_reset(user, email):
        if mailer.mode() == "smtp":
            time.sleep(random.uniform(1, 3))  # 응답 시간으로 가입 여부를 짐작하기 어렵게 한다
        return {"ok": True}
    code = verify.issue(user["id"], "reset", email)
    verify.deliver(email, code)  # Vercel은 응답한 뒤의 작업을 보장하지 않으므로 보내고 나서 응답한다
    return _shown(code)


@router.post("/reset/confirm", dependencies=[Depends(guard.limited(guard.code_limit))])
def confirm_reset(body: ResetConfirmIn):
    school = school_or_404(body.school)
    if weak := accounts.weak_password(body.password, body.number):
        raise HTTPException(422, weak)
    user = accounts.find(accounts.number_hash(school, body.number))
    key = user and verify.redeem(user["id"], "reset", body.code)
    if not key or not verify.mark(user["id"], key):
        raise HTTPException(422, "인증번호가 틀렸거나 시간이 지났습니다. 5번 틀리면 새 번호를 받아야 합니다.")
    verify.set_password(user["id"], body.password)
    return {"ok": True}


@router.post("/logout")
def logout(response: Response, login: Annotated[str | None, Cookie()] = None):
    accounts.close_session(login)
    response.delete_cookie(COOKIE)
    return {"ok": True}


@router.post("/account/delete")
def delete_account(body: PasswordIn, user: Member, response: Response):
    guard.account_limit.check(user["number_hash"], add=False)
    if not accounts.check_password(body.password, user["pw_hash"]):
        guard.account_limit.add(user["number_hash"])
        raise HTTPException(401, "비밀번호가 다릅니다.")
    accounts.delete(user["id"])
    response.delete_cookie(COOKIE)
    return {"ok": True}


@router.get("/board/{school_id}")
def list_posts(school_id: str, before: int | None = None):
    return board.posts(school_or_404(school_id)["id"], before)


@router.get("/posts/{post_id}")
def read_post(post_id: int, user: Annotated[dict | None, Depends(current)]):
    found = board.post(post_id, user and user["id"])
    if not found:
        raise HTTPException(404, "없거나 숨겨진 글입니다.")
    return found


def _allowed(text: str) -> None:
    if reason := board.problem(text):
        raise HTTPException(422, reason)


@router.post("/posts")
def write_post(body: PostIn, user: Writer):
    _allowed(f"{body.title}\n{body.body}")
    guard.post_limit.check(str(user["id"]))
    return {"id": board.write(user, body.category, body.title, body.body)}


@router.post("/posts/{post_id}/comments")
def write_comment(post_id: int, body: CommentIn, user: Writer):
    found = board.post(post_id, None)
    if not found:
        raise HTTPException(404, "없거나 숨겨진 글입니다.")
    if found["school"] != user["school"]:
        raise HTTPException(403, "우리 학교 게시판에만 댓글을 쓸 수 있습니다.")
    _allowed(body.body)
    guard.comment_limit.check(str(user["id"]))
    return {"id": board.comment(user, post_id, body.body)}


@router.delete("/{kind}s/{target}")
def delete_own(kind: Literal["post", "comment"], target: int, user: Member):
    if not board.remove(kind, target, user["id"]):
        raise HTTPException(404, "내가 쓴 글이 아니거나 이미 지운 글입니다.")
    return {"ok": True}


@router.post("/reports")
def report(body: ReportIn, user: Writer):
    guard.comment_limit.check(str(user["id"]))
    if not board.report(user, body.kind, body.id, body.reason):
        raise HTTPException(404, "없거나 숨겨진 글입니다.")
    return {"ok": True}


@router.post("/feedback", dependencies=[Depends(guard.limited(guard.feedback_limit))])
def feedback(body: FeedbackIn):
    school = school_or_404(body.school)
    # 규정을 다시 가져오면 id가 바뀔 수 있으므로 질문 내용을 함께 남긴다
    found = db.rows("SELECT category, question FROM records WHERE id = ? AND school = ?", (body.record_id, school["name"]))
    if not found:
        raise HTTPException(404, "규정을 찾을 수 없습니다.")
    db.insert("feedback", {"school": school["name"], **found[0], "solved": body.solved})
    return {"ok": True}
