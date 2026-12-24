"""학교 이메일 인증과 비밀번호 재설정. 이메일은 원문으로 저장하지 않는다."""
import hmac
import logging
import re
import secrets

from app import accounts, db, mailer
from app.settings import public

log = logging.getLogger("uvicorn.error")
MINUTES, TRIES = 10, 5
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]{1,64}@([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+)", re.ASCII)


def required() -> bool:
    """글쓰기에 인증이 필요한가. 공개된 서버에서는 메일 설정 전이라도 항상 필요하다."""
    return public() or available()


def available() -> bool:
    return mailer.mode() in ("smtp", "test")


def normalize(email: str, school: dict) -> str | None:
    """그 학교 도메인(하위 도메인 포함)의 주소만 받는다. +태그는 같은 사람이므로 떼어 낸다."""
    email = email.strip().lower()
    m = _EMAIL.fullmatch(email)
    if not m or not any(m[1] == d or m[1].endswith("." + d) for d in school["email_domains"]):
        return None
    return f"{email.split('@')[0].split('+')[0]}@{m[1]}"


def email_hash(email: str) -> str:
    return accounts.keyed(f"email:{email}")


def owner(key: str) -> int | None:
    found = db.rows("SELECT id FROM users WHERE email_hash = ?", (key,))
    return found[0]["id"] if found else None


def issue(user_id: int, purpose: str, email: str) -> str:
    """새 인증번호를 만든다. 이전 번호는 쓸 수 없게 된다."""
    code = f"{secrets.randbelow(10**6):06d}"
    with db.connect() as c:
        c.execute("DELETE FROM codes WHERE expires_at < datetime('now')")
        c.execute("INSERT OR REPLACE INTO codes (user_id, purpose, email_hash, code_hash, tries, expires_at) "
                  "VALUES (?, ?, ?, ?, 0, datetime('now', ?))",
                  (user_id, purpose, email_hash(email), accounts.keyed(f"code:{user_id}:{code}"), f"+{MINUTES} minutes"))
    return code


def deliver(email: str, code: str) -> bool:
    if mailer.mode() == "test":
        return True
    try:
        mailer.send_code(email, code)
        return True
    except Exception:
        log.exception("인증 메일 발송 실패")
        return False


def redeem(user_id: int, purpose: str, code: str) -> str | None:
    """맞으면 이메일 해시를 돌려주고 번호를 없앤다. 틀린 횟수를 먼저 올려 동시에 여러 번 찍는 것도 막는다."""
    with db.connect() as c:
        c.execute("UPDATE codes SET tries = tries + 1 WHERE user_id = ? AND purpose = ?", (user_id, purpose))
        row = c.execute("SELECT * FROM codes WHERE user_id = ? AND purpose = ? AND tries <= ? AND expires_at > datetime('now')",
                        (user_id, purpose, TRIES)).fetchone()
        if not row or not hmac.compare_digest(row["code_hash"], accounts.keyed(f"code:{user_id}:{code.strip()}")):
            return None
        c.execute("DELETE FROM codes WHERE user_id = ?", (user_id,))
        return row["email_hash"]


def mark(user_id: int, key: str) -> bool:
    """이메일 하나로 계정 하나만 인증할 수 있다."""
    with db.connect() as c:
        if c.execute("SELECT 1 FROM users WHERE email_hash = ? AND id != ?", (key, user_id)).fetchone():
            return False
        c.execute("UPDATE users SET verified = 1, email_hash = ? WHERE id = ?", (key, user_id))
    return True


def can_reset(user: dict, email: str) -> bool:
    """인증한 계정은 그때 쓴 이메일로만, 인증 전 계정은 아직 안 쓴 학교 이메일로 되찾을 수 있다."""
    key = email_hash(email)
    return user["email_hash"] == key if user["verified"] and user["email_hash"] else owner(key) in (None, user["id"])


def set_password(user_id: int, password: str) -> None:
    """비밀번호를 바꾸고 다른 기기의 로그인을 모두 끊는다."""
    with db.connect() as c:
        c.execute("UPDATE users SET pw_hash = ? WHERE id = ?", (accounts.hash_password(password), user_id))
        c.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
