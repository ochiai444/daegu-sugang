import os
import re
import sqlite3
from contextlib import contextmanager
from functools import cache
from pathlib import Path

from app import turso
from app.settings import on_vercel

ROOT = Path(__file__).resolve().parent.parent

SCHEMA = """
CREATE TABLE IF NOT EXISTS records (
  id INTEGER PRIMARY KEY, category TEXT NOT NULL, question TEXT NOT NULL,
  answer TEXT NOT NULL, answered_on TEXT NOT NULL DEFAULT '',
  school TEXT NOT NULL DEFAULT '', source TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS turns (
  id INTEGER PRIMARY KEY, session_id TEXT NOT NULL,
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  question TEXT NOT NULL, answer TEXT NOT NULL, status TEXT NOT NULL,
  source_ids TEXT NOT NULL, model TEXT NOT NULL,
  input_tokens INTEGER NOT NULL, output_tokens INTEGER NOT NULL,
  cache_read_tokens INTEGER NOT NULL, cache_write_tokens INTEGER NOT NULL,
  cost_usd REAL, latency_ms INTEGER NOT NULL,
  school TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS turns_session ON turns(session_id, id);
-- 민원. 신청서로 직접 접수하면 turn_id가 없고, 챗봇에서 넘기면 해당 대화를 가리킨다.
CREATE TABLE IF NOT EXISTS inquiries (
  id INTEGER PRIMARY KEY, session_id TEXT NOT NULL,
  turn_id INTEGER UNIQUE REFERENCES turns(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  category TEXT NOT NULL, question TEXT NOT NULL, bot_answer TEXT,
  reply TEXT, replied_at TEXT, school TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS inquiries_session ON inquiries(session_id, id);
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY AUTOINCREMENT, school TEXT NOT NULL, number_hash TEXT NOT NULL UNIQUE,
  nickname TEXT NOT NULL UNIQUE, pw_hash TEXT NOT NULL, banned INTEGER NOT NULL DEFAULT 0,
  verified INTEGER NOT NULL DEFAULT 0, email_hash TEXT,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS codes (
  user_id INTEGER NOT NULL, purpose TEXT NOT NULL, email_hash TEXT NOT NULL, code_hash TEXT NOT NULL,
  tries INTEGER NOT NULL, expires_at TEXT NOT NULL, PRIMARY KEY (user_id, purpose)
);
CREATE TABLE IF NOT EXISTS sessions (
  token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), expires_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS posts (
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL REFERENCES users(id), school TEXT NOT NULL,
  category TEXT NOT NULL, title TEXT NOT NULL, body TEXT NOT NULL, hidden INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS posts_school ON posts(school, id);
CREATE TABLE IF NOT EXISTS comments (
  id INTEGER PRIMARY KEY AUTOINCREMENT, post_id INTEGER NOT NULL REFERENCES posts(id),
  user_id INTEGER NOT NULL REFERENCES users(id), body TEXT NOT NULL, hidden INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS comments_post ON comments(post_id, id);
CREATE TABLE IF NOT EXISTS reports (
  user_id INTEGER NOT NULL, kind TEXT NOT NULL, target_id INTEGER NOT NULL, reason TEXT NOT NULL,
  created_at TEXT NOT NULL DEFAULT (datetime('now')), PRIMARY KEY (user_id, kind, target_id)
);
CREATE TABLE IF NOT EXISTS feedback (
  id INTEGER PRIMARY KEY, school TEXT NOT NULL, category TEXT NOT NULL, question TEXT NOT NULL,
  solved INTEGER NOT NULL, created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS limits (
  key TEXT PRIMARY KEY, n INTEGER NOT NULL, expires_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sources (
  url TEXT PRIMARY KEY, baseline TEXT, latest TEXT, error TEXT,
  checked_at TEXT NOT NULL DEFAULT (datetime('now'))
);
"""

# 이전 버전의 tickets 테이블을 옮긴다
MIGRATE = """
INSERT INTO inquiries (id, session_id, turn_id, created_at, category, question, bot_answer, reply, replied_at)
  SELECT k.id, t.session_id, k.turn_id, k.created_at, '챗봇 상담', t.question, t.answer, k.reply, k.replied_at
  FROM tickets k JOIN turns t ON t.id = k.turn_id;
DROP TABLE tickets;
"""


USERS_EMAIL = "CREATE UNIQUE INDEX IF NOT EXISTS users_email ON users(email_hash) WHERE email_hash IS NOT NULL"


def remote() -> bool:
    if os.environ.get("TURSO_DATABASE_URL"):
        return True
    if on_vercel():  # Vercel의 파일은 곧 사라지므로 조용히 파일 DB로 넘어가지 않는다
        raise RuntimeError("Vercel에서는 TURSO_DATABASE_URL과 TURSO_AUTH_TOKEN을 설정해야 합니다.")
    return False


@cache
def _prepare_remote(url: str) -> None:
    """프로세스마다 한 번, 없는 표를 만든다."""
    text = re.sub(r"--[^\n]*", "", SCHEMA)
    turso.script([s for s in map(str.strip, text.split(";")) if s] + [USERS_EMAIL])


def path() -> Path:
    return Path(os.environ.get("CHATBOT_DB", ROOT / "data" / "chatbot.db"))


@contextmanager
def connect():
    """with 안의 문장을 한 트랜잭션으로 묶는다."""
    if remote():
        _prepare_remote(os.environ["TURSO_DATABASE_URL"])
        conn = turso.Connection(begin=True)
        try:
            yield conn
        except BaseException:
            try:
                conn.finish(ok=False)
            except (sqlite3.Error, OSError):
                pass  # 원래 오류를 알린다. 끝내지 못한 트랜잭션은 서버가 5초 뒤 취소한다
            raise
        conn.finish(ok=True)
        return
    conn = sqlite3.connect(path())
    conn.row_factory = sqlite3.Row
    try:
        conn.executescript(SCHEMA)
        if conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'tickets'").fetchone():
            conn.executescript("BEGIN;" + MIGRATE + "COMMIT;")
        # 이메일 인증이 없던 버전의 회원 테이블에 열을 더한다
        if "verified" not in {r["name"] for r in conn.execute("PRAGMA table_info(users)")}:
            conn.execute("ALTER TABLE users ADD COLUMN verified INTEGER NOT NULL DEFAULT 0")
            conn.execute("ALTER TABLE users ADD COLUMN email_hash TEXT")
        conn.execute(USERS_EMAIL)
        # 학교 구분이 없던 버전의 테이블에 열을 더한다
        for table, column in (("records", "school"), ("records", "source"), ("turns", "school"), ("inquiries", "school")):
            if column not in {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} TEXT NOT NULL DEFAULT ''")
        with conn:
            yield conn
    finally:
        conn.close()


def rows(sql: str, args=()) -> list[dict]:
    if remote():
        _prepare_remote(os.environ["TURSO_DATABASE_URL"])
        return list(turso.once(sql, args))
    with connect() as c:
        return [dict(r) for r in c.execute(sql, args)]


def insert(table: str, values: dict) -> int:
    cols = ", ".join(values)
    with connect() as c:
        return c.execute(f"INSERT INTO {table} ({cols}) VALUES ({', '.join('?' * len(values))})",
                         tuple(values.values())).lastrowid


def replace_records(records: list[dict], version: str = "") -> None:
    with connect() as c:
        c.execute("INSERT OR REPLACE INTO meta VALUES ('rules', ?)", (version,))
        c.execute("DELETE FROM records")
        c.executemany("INSERT INTO records (id, school, category, question, answer, answered_on, source) "
                      "VALUES (:id, :school, :category, :question, :answer, :answered_on, :source)", records)


def meta(key: str) -> str | None:
    found = rows("SELECT value FROM meta WHERE key = ?", (key,))
    return found[0]["value"] if found else None
