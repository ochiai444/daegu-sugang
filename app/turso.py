"""Turso(클라우드 SQLite)를 sqlite3와 비슷하게 쓰는 작은 연결부.

공식 SQL over HTTP 규약만 쓴다: https://docs.turso.tech/sdk/http/reference
트랜잭션은 5초 안에 끝나야 하므로, 안에서 외부 요청을 보내지 않는다.
"""
import os
import sqlite3
from functools import cache

import httpx2


@cache
def _http() -> httpx2.Client:
    return httpx2.Client(timeout=15, headers={"Authorization": f"Bearer {os.environ.get('TURSO_AUTH_TOKEN', '')}"})


def _url() -> str:
    url = os.environ["TURSO_DATABASE_URL"].rstrip("/")
    for scheme in ("libsql://", "turso://"):
        url = url.replace(scheme, "https://", 1) if url.startswith(scheme) else url
    return url


def _encode(v) -> dict:
    if v is None:
        return {"type": "null"}
    if isinstance(v, (bool, int)):
        return {"type": "integer", "value": str(int(v))}
    if isinstance(v, float):
        return {"type": "float", "value": v}
    return {"type": "text", "value": str(v)}


def _decode(v: dict):
    kind = v["type"]
    return None if kind == "null" else int(v["value"]) if kind == "integer" else float(v["value"]) if kind == "float" else v["value"]


class Result:
    def __init__(self, raw: dict):
        cols = [c["name"] for c in raw["cols"]]
        self._rows = [dict(zip(cols, map(_decode, row))) for row in raw["rows"]]
        self.rowcount = raw["affected_row_count"]
        self.lastrowid = int(raw["last_insert_rowid"]) if raw.get("last_insert_rowid") is not None else None

    def __iter__(self):
        return iter(self._rows)

    def fetchone(self):
        return self._rows[0] if self._rows else None


def _statement(sql: str, args=()) -> dict:
    stmt = {"sql": sql}
    if isinstance(args, dict):
        stmt["named_args"] = [{"name": k, "value": _encode(v)} for k, v in args.items()]
    elif args:
        stmt["args"] = [_encode(v) for v in args]
    return {"type": "execute", "stmt": stmt}


class Connection:
    """begin=True면 첫 문장과 함께 트랜잭션을 연다."""

    def __init__(self, begin: bool):
        self.baton, self.base, self.begin, self.open = None, _url(), begin, False

    def _send(self, requests: list[dict]) -> list[Result]:
        r = _http().post(f"{self.base}/v2/pipeline", json={"baton": self.baton, "requests": requests})
        if r.status_code != 200:
            raise sqlite3.OperationalError(f"Turso HTTP {r.status_code}: {r.text[:200]}")
        body = r.json()
        self.baton, self.base = body.get("baton"), body.get("base_url") or self.base
        out = []
        for item in body["results"]:
            if item["type"] == "error":
                message = item["error"].get("message", "")
                raise (sqlite3.IntegrityError if "constraint" in message.lower() else sqlite3.OperationalError)(message)
            if item["response"]["type"] == "execute":
                out.append(Result(item["response"]["result"]))
        return out

    def _run(self, statements: list[dict]) -> list[Result]:
        if self.begin and not self.open:
            self.open = True
            return self._send([_statement("BEGIN IMMEDIATE"), *statements])[1:]
        return self._send(statements)

    def execute(self, sql: str, args=()) -> Result:
        return self._run([_statement(sql, args)])[0]

    def executemany(self, sql: str, rows) -> None:
        if rows := [_statement(sql, r) for r in rows]:
            self._run(rows)

    def finish(self, ok: bool) -> None:
        if self.open:
            self._send([_statement("COMMIT" if ok else "ROLLBACK"), {"type": "close"}])
            self.open = False


def once(sql: str, args=()) -> Result:
    """트랜잭션 없이 문장 하나를 한 번의 왕복으로 실행한다."""
    return Connection(False)._send([_statement(sql, args), {"type": "close"}])[0]


def script(statements: list[str]) -> None:
    Connection(False)._send([*map(_statement, statements), {"type": "close"}])
