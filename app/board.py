"""학교별 게시판. 읽기는 누구나, 쓰기는 그 학교로 가입한 회원만 할 수 있다."""
import re

from app import db
from app.privacy import mask

CATEGORIES = ("질문", "정보", "자유")
HIDE_AT = 3  # 서로 다른 회원 3명이 신고하면 운영자가 볼 때까지 숨긴다
PAGE = 20
_TRADE = re.compile(r"(강의|과목|수강|자리|꿀강|분반).{0,15}(팝니다|팔아요|팔게요|삽니다|삽니당|판매|양도|매매|거래|교환(?!\s?학생))", re.S)
TABLE = {"post": "posts", "comment": "comments"}


def problem(text: str) -> str | None:
    if _TRADE.search(text):
        return "수강 자리를 사고팔거나 주고받는 글은 올릴 수 없습니다. 학교에서 징계를 받을 수 있습니다."
    if len(re.findall(r"https?://", text)) > 3:
        return "링크는 3개까지만 넣을 수 있습니다."
    return None


def posts(school_id: str, before: int | None) -> list[dict]:
    return db.rows("""SELECT p.id, p.category, p.title, p.created_at, u.nickname,
        (SELECT count(*) FROM comments c WHERE c.post_id = p.id AND NOT c.hidden) comments
        FROM posts p JOIN users u ON u.id = p.user_id WHERE p.school = ? AND NOT p.hidden AND p.id < ?
        ORDER BY p.id DESC LIMIT ?""", (school_id, before or 2**62, PAGE))


def post(post_id: int, viewer: int | None) -> dict | None:
    found = db.rows("""SELECT p.id, p.school, p.category, p.title, p.body, p.created_at, u.nickname, p.user_id IS ? mine
        FROM posts p JOIN users u ON u.id = p.user_id WHERE p.id = ? AND NOT p.hidden""", (viewer, post_id))
    if not found:
        return None
    comments = db.rows("""SELECT c.id, c.body, c.created_at, u.nickname, c.user_id IS ? mine
        FROM comments c JOIN users u ON u.id = c.user_id WHERE c.post_id = ? AND NOT c.hidden ORDER BY c.id LIMIT 300""", (viewer, post_id))
    return {**found[0], "comments": comments}


def write(user: dict, category: str, title: str, body: str) -> int:
    return db.insert("posts", {"user_id": user["id"], "school": user["school"], "category": category,
                               "title": mask(title), "body": mask(body)})


def comment(user: dict, post_id: int, body: str) -> int:
    return db.insert("comments", {"user_id": user["id"], "post_id": post_id, "body": mask(body)})


def remove(kind: str, target: int, user_id: int | None = None) -> bool:
    """user_id를 주면 본인 글일 때만 지운다."""
    with db.connect() as c:
        done = c.execute(f"DELETE FROM {TABLE[kind]} WHERE id = ? AND (? IS NULL OR user_id = ?)", (target, user_id, user_id)).rowcount
        if done:
            c.execute("DELETE FROM reports WHERE kind = ? AND target_id = ?", (kind, target))
            if kind == "post":
                c.execute("DELETE FROM reports WHERE kind = 'comment' AND target_id IN (SELECT id FROM comments WHERE post_id = ?)", (target,))
                c.execute("DELETE FROM comments WHERE post_id = ?", (target,))
    return bool(done)


def report(user: dict, kind: str, target: int, reason: str) -> bool:
    with db.connect() as c:
        if not c.execute(f"SELECT 1 FROM {TABLE[kind]} WHERE id = ? AND NOT hidden", (target,)).fetchone():
            return False
        c.execute("INSERT OR IGNORE INTO reports (user_id, kind, target_id, reason) VALUES (?, ?, ?, ?)", (user["id"], kind, target, mask(reason)))
        c.execute(f"UPDATE {TABLE[kind]} SET hidden = 1 WHERE id = ? AND "
                  "(SELECT count(*) FROM reports WHERE kind = ? AND target_id = ?) >= ?", (target, kind, target, HIDE_AT))
    return True


def reported() -> list[dict]:
    """신고되었거나 숨겨진 글과 댓글"""
    out = []
    for kind, table, text in (("post", "posts", "t.title || char(10) || t.body"), ("comment", "comments", "t.body")):
        out += db.rows(f"""SELECT '{kind}' kind, t.id, {text} text, t.hidden, t.created_at, u.nickname, u.banned,
            (SELECT count(*) FROM reports r WHERE r.kind = '{kind}' AND r.target_id = t.id) reports,
            (SELECT group_concat(r.reason, ', ') FROM reports r WHERE r.kind = '{kind}' AND r.target_id = t.id AND r.reason != '') reasons
            FROM {table} t JOIN users u ON u.id = t.user_id
            WHERE t.hidden OR EXISTS (SELECT 1 FROM reports r WHERE r.kind = '{kind}' AND r.target_id = t.id)
            ORDER BY t.id DESC LIMIT 100""")
    return sorted(out, key=lambda r: -r["reports"])


def moderate(kind: str, target: int, action: str) -> bool:
    table = TABLE[kind]
    if action == "delete":
        return remove(kind, target)
    with db.connect() as c:
        if action == "ban":  # 글을 숨기고 작성자가 다시 로그인하지 못하게 한다
            c.execute(f"UPDATE users SET banned = 1 WHERE id = (SELECT user_id FROM {table} WHERE id = ?)", (target,))
        done = c.execute(f"UPDATE {table} SET hidden = ? WHERE id = ?", (action != "restore", target)).rowcount
        if action == "restore":
            c.execute("DELETE FROM reports WHERE kind = ? AND target_id = ?", (kind, target))
    return bool(done)
