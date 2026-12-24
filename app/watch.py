"""출처 페이지가 바뀌었는지 확인한다. 바뀌면 운영자가 규정을 다시 읽고 확인 처리한다.

페이지 전체가 아니라 수강신청과 관계있는 줄만 비교해, 조회수나 광고가 바뀐 것은 무시한다.
"""
import io
import json
import re
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser

import httpx2
from pypdf import PdfReader

from app import db, service

EVERY_DAYS = 7
_KEY = re.compile(r"수강|학점|재이수|정정|폐강|철회|정원|이월|평점|개강")
_NOISE = re.compile(r"조회(수|\s)*:?\s*[\d,]+(회)?|\d+회 다운로드|다운로드\s*:?\s*[\d,]+|댓글\s*\d+")


class _Text(HTMLParser):
    BREAK = {"p", "div", "tr", "li", "br", "td", "th", "dt", "dd", "h1", "h2", "h3", "h4", "h5"}

    def __init__(self):
        super().__init__()
        self.out, self.skip = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript"):
            self.skip += 1
        elif tag in self.BREAK:
            self.out.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript") and self.skip:
            self.skip -= 1

    def handle_data(self, data):
        if not self.skip:
            self.out.append(data)


def key_lines(content: bytes) -> list[str]:
    if content[:5] == b"%PDF-":
        text = "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(content)).pages)
    else:
        try:
            html = content.decode("utf-8")
        except UnicodeDecodeError:
            html = content.decode("cp949", "replace")
        parser = _Text()
        parser.feed(html)
        text = "".join(parser.out)
    lines = (" ".join(_NOISE.sub("", line).split()) for line in text.splitlines())
    return sorted({line[:400] for line in lines if len(line) > 5 and _KEY.search(line)})


def fetch(url: str) -> bytes:
    r = httpx2.get(url, timeout=30, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0 (compatible; rule-checker)"})
    r.raise_for_status()
    return r.content


def sources() -> list[str]:
    rules = {r["source"] for r in db.rows("SELECT DISTINCT source FROM records")}
    # 지난 일정의 출처는 새 학기 일정이 올라오면 바뀌므로 함께 지켜본다
    return sorted(rules | {s["source"] for s in service.schedules() + service.past_schedules()})


def _check(url: str) -> dict:
    try:
        lines = key_lines(fetch(url))
        if not lines:
            raise ValueError("수강신청 내용을 찾지 못함")
        return {"url": url, "lines": json.dumps(lines, ensure_ascii=False), "error": None}
    except Exception as e:  # 학교 서버 하나의 문제로 전체 확인을 멈추지 않는다
        return {"url": url, "lines": None, "error": f"{type(e).__name__}: {e}"[:200]}


def run() -> dict:
    """처음 본 주소는 기준으로 저장하고, 다음부터 기준과 비교한다."""
    urls = sources()
    with ThreadPoolExecutor(6) as pool:
        results = list(pool.map(_check, urls))
    with db.connect() as c:
        c.execute(f"DELETE FROM sources WHERE url NOT IN ({', '.join('?' * len(urls))})", urls)
        c.executemany("INSERT INTO sources (url, baseline, latest, error) VALUES (:url, :lines, :lines, :error) "
                      "ON CONFLICT(url) DO UPDATE SET checked_at = datetime('now'), error = :error, "
                      "latest = coalesce(:lines, latest), baseline = coalesce(baseline, :lines)", results)
    found = status()
    return {"checked": len(urls), "changed": sum(s["state"] == "changed" for s in found), "errors": sum(s["state"] == "error" for s in found)}


def status() -> list[dict]:
    used = {}
    for r in db.rows("SELECT DISTINCT school, source FROM records") + service.schedules() + service.past_schedules():
        used.setdefault(r["source"], r["school"])
    out = []
    for r in db.rows("SELECT * FROM sources"):
        old, new = json.loads(r["baseline"] or "[]"), json.loads(r["latest"] or "[]")
        state = "changed" if old != new else "error" if r["error"] else "ok"
        out.append({"url": r["url"], "school": used.get(r["url"], ""), "state": state, "error": r["error"], "checked_at": r["checked_at"],
                    "added": [x for x in new if x not in old][:15], "removed": [x for x in old if x not in new][:15]})
    return sorted(out, key=lambda s: ("changed", "error", "ok").index(s["state"]))


def accept(url: str) -> bool:
    with db.connect() as c:
        return bool(c.execute("UPDATE sources SET baseline = latest WHERE url = ?", (url,)).rowcount)


def due() -> bool:
    return bool(db.rows("SELECT coalesce(max(checked_at), '') < datetime('now', ?) d FROM sources", (f"-{EVERY_DAYS} days",))[0]["d"])
