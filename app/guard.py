"""인터넷에 공개할 때 필요한 보호 장치: 횟수 제한, 비용 한도, 기록 삭제, 보안 헤더."""
import os
import threading
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse

from app import accounts, db, mailer
from app.settings import on_vercel, public

MAX_BODY = 32_000  # 바이트. 제보 3000자(한글 9KB)보다 넉넉하다
CHAT_DAYS, INQUIRY_DAYS = 30, 90


class Limiter:
    """횟수 제한. shared면 여러 서버가 함께 세도록 클라우드 DB에 기록하고, 아니면 메모리에서 센다."""

    def __init__(self, *rules: tuple[int, int], name: str = "", shared: bool = True):
        self.rules = rules  # (횟수, 초)
        self.name, self.shared = name, shared
        self.hits: dict[str, deque] = defaultdict(deque)
        self.lock = threading.Lock()

    def _wait(self, key: str, now: float) -> int:
        """더 기다려야 하는 초. 0이면 가능하다."""
        times, longest = self.hits[key], max(s for _, s in self.rules)
        while times and times[0] <= now - longest:
            times.popleft()
        wait = 0.0
        for count, seconds in self.rules:
            recent = [t for t in times if t > now - seconds]
            if len(recent) >= count:
                wait = max(wait, recent[-count] + seconds - now)
        return int(wait) + 1 if wait > 0 else 0

    def _db(self, key: str, add: bool, enforce: bool) -> int:
        """고정 구간으로 센다. 키에 IP가 들어가므로 해시로 바꿔 저장한다."""
        now, wait = int(time.time()), 0
        for count, seconds in self.rules:
            start = now - now % seconds
            row = f"{accounts.keyed(f'limit:{self.name}:{key}')[:32]}:{seconds}:{start}"
            if add:
                found = db.rows("INSERT INTO limits VALUES (?, 1, ?) ON CONFLICT(key) DO UPDATE SET n = n + 1 RETURNING n", (row, start + seconds))
                over = found[0]["n"] > count
            else:
                found = db.rows("SELECT n FROM limits WHERE key = ?", (row,))
                over = bool(found) and found[0]["n"] >= count
            if over and enforce:
                wait = max(wait, start + seconds - now)
        return wait

    def check(self, key: str, *, add: bool = True) -> None:
        if self.shared and db.remote():
            wait = self._db(key, add, True)
        else:
            now = time.monotonic()
            with self.lock:
                if len(self.hits) > 10_000:  # 오래된 IP가 메모리에 계속 쌓이지 않게 한다
                    for k in list(self.hits):
                        self._wait(k, now)
                        if not self.hits[k]:
                            del self.hits[k]
                wait = self._wait(key, now)
                if add and not wait:
                    self.hits[key].append(now)
        if wait:
            raise HTTPException(429, f"요청이 너무 많습니다. 약 {-(-wait // 60)}분 뒤에 다시 시도해 주세요.", {"Retry-After": str(wait)})

    def add(self, key: str) -> None:
        if self.shared and db.remote():
            self._db(key, True, False)
            return
        with self.lock:
            self.hits[key].append(time.monotonic())


# 학교 와이파이는 여러 학생이 한 IP를 함께 쓰므로 한 사람 기준보다 넉넉하게 둔다
chat_limit = Limiter((20, 60), (300, 86_400), name="chat")
search_limit = Limiter((120, 60), name="search", shared=False)
inquiry_limit = Limiter((10, 600), name="inquiry")
login_limit = Limiter((10, 900), name="admin")  # 실패한 로그인만 센다
student_limit = Limiter((20, 900), name="student")  # 학생 로그인 실패, IP별
account_limit = Limiter((5, 900), name="account")  # 학생 로그인 실패, 계정별
signup_limit = Limiter((40, 3600), name="signup")
mail_ip_limit = Limiter((15, 3600), name="mail_ip")
mail_to_limit = Limiter((1, 45), (4, 3600), name="mail_to")  # 받는 주소별
mail_total_limit = Limiter((300, 86_400), name="mail")  # 전체. 메일 서비스의 하루 한도보다 작게 둔다
code_limit = Limiter((30, 900), name="code")
post_limit = Limiter((5, 600), (30, 86_400), name="post")  # 회원별
comment_limit = Limiter((20, 600), name="comment")
feedback_limit = Limiter((30, 600), name="feedback", shared=False)
ALL = (chat_limit, search_limit, inquiry_limit, login_limit, student_limit, account_limit, signup_limit,
       mail_ip_limit, mail_to_limit, mail_total_limit, code_limit, post_limit, comment_limit, feedback_limit)


def ip(request: Request) -> str:
    if on_vercel():  # Vercel이 직접 덮어써서 보내는 사람이 속일 수 없다
        return request.headers.get("x-forwarded-for", "unknown").split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def https(request: Request) -> bool:
    return on_vercel() or request.url.scheme == "https"


def limited(limiter: Limiter):
    def dependency(request: Request):
        limiter.check(ip(request))
    return dependency


def daily_budget() -> float:
    return float(os.environ.get("CHAT_DAILY_USD", "1"))


def check_budget() -> None:
    """오늘(UTC) 쓴 챗봇 비용이 한도에 닿으면 막는다. 동시에 처리 중인 질문만큼은 조금 넘을 수 있다."""
    spent = db.rows("SELECT coalesce(sum(cost_usd), 0) s FROM turns WHERE created_at >= date('now')")[0]["s"]
    if spent >= daily_budget():
        raise HTTPException(503, "오늘 챗봇 이용량을 모두 썼습니다. 내일 다시 이용해 주세요.")


_BLANK = "UPDATE turns SET question = '', answer = '', session_id = '', source_ids = '[]' WHERE "


def purge() -> None:
    """보관 기간이 지난 글을 지운다. 대화의 토큰과 비용 숫자는 통계용으로 남긴다."""
    with db.connect() as c:
        c.execute("DELETE FROM limits WHERE expires_at < ?", (int(time.time()),))
        c.execute("DELETE FROM codes WHERE expires_at < datetime('now')")
        c.execute("DELETE FROM sessions WHERE expires_at < datetime('now')")
        c.execute("DELETE FROM inquiries WHERE created_at < datetime('now', ?)", (f"-{INQUIRY_DAYS} days",))
        c.execute(_BLANK + "session_id != '' AND created_at < datetime('now', ?)", (f"-{CHAT_DAYS} days",))


def forget(session: str) -> None:
    """한 브라우저의 대화 내용과 제보를 지운다."""
    with db.connect() as c:
        c.execute("DELETE FROM inquiries WHERE session_id = ?", (session,))
        c.execute(_BLANK + "session_id = ?", (session,))


def admin_problem() -> str | None:
    """운영자 화면을 열 수 없는 이유. 공개된 서버에서는 약한 계정을 쓰지 못하게 한다."""
    password = os.environ.get("ADMIN_PASSWORD")
    if not password:
        return "ADMIN_PASSWORD 환경변수를 설정해야 운영자 화면을 쓸 수 있습니다."
    if public() and not os.environ.get("ADMIN_USER"):
        return "공개된 서버에서는 ADMIN_USER도 설정해야 합니다."
    if public() and len(password) < 8:
        return "공개된 서버에서는 ADMIN_PASSWORD가 8자 이상이어야 합니다."
    return None


def check_settings() -> None:
    """위험하거나 앞뒤가 맞지 않는 설정이면 시작하지 않는다."""
    if mailer.mode() not in ("", "smtp", "test"):
        raise RuntimeError("MAIL_MODE는 smtp 또는 test여야 합니다.")
    if mailer.mode() == "smtp" and (missing := mailer.missing()):
        raise RuntimeError(f"메일 설정이 빠졌습니다: {', '.join(missing)}")
    if public() and mailer.mode() == "test":
        raise RuntimeError("공개된 서버에서는 MAIL_MODE=test를 쓸 수 없습니다. 인증번호가 화면에 나와 누구나 통과할 수 있습니다.")
    if on_vercel():
        db.remote()
        if len(os.environ.get("APP_SECRET", "")) < 32:
            raise RuntimeError("Vercel에서는 APP_SECRET을 32자 이상의 임의 문자열로 설정해야 합니다.")


async def protect(request: Request, call_next):
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        size = request.headers.get("content-length", "0" if request.method == "DELETE" else "")
        if not size.isdigit():
            return JSONResponse({"detail": "잘못된 요청입니다."}, 411)
        if int(size) > MAX_BODY:
            return JSONResponse({"detail": "내용이 너무 깁니다."}, 413)
    response = await call_next(request)
    response.headers.update({
        "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self'; "
                                   "connect-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'",
        "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer"})
    if request.url.path.startswith(("/api/", "/admin")):
        response.headers["Cache-Control"] = "no-store"
    if https(request):
        response.headers["Strict-Transport-Security"] = "max-age=31536000"
    return response
