"""대학 + 학번으로 가입하고 로그인한다.

학교에 등록된 학생인지 확인하는 것은 아니다. 학번은 원문으로 저장하지 않고 서버 비밀키로 만든 해시만 둔다.
학교 포털 비밀번호는 절대 받지 않는다.
"""
import hashlib
import hmac
import os
import re
import secrets
from functools import cache

from app import db

SESSION_DAYS = 180


@cache
def _secret() -> bytes:
    if value := os.environ.get("APP_SECRET"):
        return value.encode()
    path = db.path().parent / "secret.key"  # 잃어버리면 기존 회원이 로그인할 수 없다
    try:
        with open(path, "x", encoding="ascii") as f:
            f.write(secrets.token_hex(32))
    except FileExistsError:
        pass
    return path.read_text("ascii").encode()


def keyed(text: str) -> str:
    """서버 비밀키가 없으면 원래 값을 추측해 볼 수 없는 해시"""
    return hmac.new(_secret(), text.encode(), hashlib.sha256).hexdigest()


def number_hash(school: dict, number: str) -> str:
    return keyed(f"{school['id']}:{number.upper()}")


def _scrypt(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    return f"{salt.hex()}:{_scrypt(password, salt).hex()}"


def check_password(password: str, stored: str) -> bool:
    salt, digest = stored.split(":")
    return hmac.compare_digest(_scrypt(password, bytes.fromhex(salt)).hex(), digest)


def weak_password(password: str, number: str) -> str | None:
    if len(password) < 6:
        return "비밀번호는 6자 이상이어야 합니다."
    if password in number or number in password or len(set(password)) < 3 or password in "01234567890123456789":
        return "학번이나 연속된 숫자처럼 추측하기 쉬운 비밀번호는 쓸 수 없습니다."
    return None


def find(key: str) -> dict | None:
    return next(iter(db.rows("SELECT * FROM users WHERE number_hash = ?", (key,))), None)


def create(school: dict, key: str, password: str) -> dict:
    short = re.sub("대학교", "대", school["name"])
    with db.connect() as c:
        while True:
            nickname = f"{short} {secrets.randbelow(9000) + 1000}"
            if not c.execute("SELECT 1 FROM users WHERE nickname = ?", (nickname,)).fetchone():
                break
        c.execute("INSERT OR IGNORE INTO users (school, number_hash, nickname, pw_hash) VALUES (?, ?, ?, ?)",
                  (school["id"], key, nickname, hash_password(password)))
    return find(key)


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def open_session(user_id: int) -> str:
    token = secrets.token_urlsafe(32)
    with db.connect() as c:
        c.execute("DELETE FROM sessions WHERE expires_at < datetime('now')")
        c.execute("INSERT INTO sessions VALUES (?, ?, datetime('now', ?))", (_token_hash(token), user_id, f"+{SESSION_DAYS} days"))
    return token


def by_token(token: str | None) -> dict | None:
    if not token:
        return None
    return next(iter(db.rows("SELECT u.* FROM sessions s JOIN users u ON u.id = s.user_id "
                             "WHERE s.token_hash = ? AND s.expires_at > datetime('now') AND NOT u.banned", (_token_hash(token),))), None)


def close_session(token: str | None) -> None:
    if token:
        with db.connect() as c:
            c.execute("DELETE FROM sessions WHERE token_hash = ?", (_token_hash(token),))


def delete(user_id: int) -> None:
    """탈퇴: 글과 댓글도 함께 지운다. 다른 사람의 글에 달린 신고 기록도 남기지 않는다."""
    with db.connect() as c:
        c.execute("DELETE FROM reports WHERE user_id = ? OR (kind = 'post' AND target_id IN (SELECT id FROM posts WHERE user_id = ?)) "
                  "OR (kind = 'comment' AND target_id IN (SELECT id FROM comments WHERE user_id = ? OR post_id IN (SELECT id FROM posts WHERE user_id = ?)))",
                  (user_id,) * 4)
        c.execute("DELETE FROM comments WHERE user_id = ? OR post_id IN (SELECT id FROM posts WHERE user_id = ?)", (user_id,) * 2)
        for table, column in (("posts", "user_id"), ("sessions", "user_id"), ("codes", "user_id"), ("users", "id")):
            c.execute(f"DELETE FROM {table} WHERE {column} = ?", (user_id,))
