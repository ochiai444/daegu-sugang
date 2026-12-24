"""문서에 적힌 SQL over HTTP 규약을 sqlite3로 흉내 낸다. 연결은 baton으로 이어지고, 쓴 baton은 다시 쓸 수 없다."""
import json
import re
import secrets
import sqlite3

import httpx2


class FakeTurso:
    def __init__(self, path):
        self.path, self.open, self.calls = str(path), {}, 0

    def _value(self, v):
        return None if v["type"] == "null" else int(v["value"]) if v["type"] == "integer" else v["value"]

    def _execute(self, conn, stmt):
        args = ({a["name"]: self._value(a["value"]) for a in stmt["named_args"]} if "named_args" in stmt
                else [self._value(a) for a in stmt.get("args", [])])
        cur = conn.execute(stmt["sql"], args)
        rows = cur.fetchall()
        enc = lambda v: ({"type": "null"} if v is None else {"type": "integer", "value": str(v)} if isinstance(v, int)
                         else {"type": "float", "value": v} if isinstance(v, float) else {"type": "text", "value": v})
        write = re.match(r"\s*(INSERT|UPDATE|DELETE)", stmt["sql"], re.I)
        return {"cols": [{"name": d[0]} for d in cur.description or []], "rows": [[enc(v) for v in r] for r in rows],
                "affected_row_count": max(cur.rowcount, 0) if write else 0,
                "last_insert_rowid": str(cur.lastrowid) if write and cur.lastrowid else None}

    def __call__(self, request):
        assert request.url.path == "/v2/pipeline" and request.headers["authorization"] == "Bearer tok"
        self.calls += 1
        body, results, closed = json.loads(request.content), [], False
        if body["baton"]:
            conn = self.open.pop(body["baton"])
        else:
            conn = sqlite3.connect(self.path, isolation_level=None, check_same_thread=False, timeout=3)
        for r in body["requests"]:
            if r["type"] == "close":
                conn.close()
                closed = True
                results.append({"type": "ok", "response": {"type": "close"}})
                continue
            try:
                results.append({"type": "ok", "response": {"type": "execute", "result": self._execute(conn, r["stmt"])}})
            except sqlite3.Error as e:
                results.append({"type": "error", "error": {"message": str(e)}})
        baton = None
        if not closed:
            baton = secrets.token_hex(8)
            self.open[baton] = conn
        return httpx2.Response(200, json={"baton": baton, "base_url": None, "results": results})
