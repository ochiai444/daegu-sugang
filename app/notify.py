"""운영자에게 하루 한 번 보내는 알림. 새 소식이 있을 때만 보낸다.

학생이 쓴 글은 메일에 옮기지 않고 건수와 학교만 알린다. 내용은 운영자 화면에서 확인한다.
"""
import hashlib
import json
import logging
import os
from collections import Counter

from app import db, mailer, schools, watch
from app.settings import origin

log = logging.getLogger("uvicorn.error")


def collect() -> tuple[list[str], dict]:
    """알릴 내용과, 보낸 뒤 저장할 표시"""
    seen = json.loads(db.meta("notified") or "{}")
    names = {s["id"]: s["name"] for s in schools.all_schools()}
    lines = []
    count = lambda rows: ", ".join(f"{k} {n}건" for k, n in Counter(r["k"] for r in rows).most_common())

    requests = db.rows("SELECT id, school || ' ' || category k FROM inquiries WHERE id > ? AND reply IS NULL ORDER BY id", (seen.get("inquiry", 0),))
    if requests:
        lines.append(f"새 정보 제보 {len(requests)}건: {count(requests)}")
    reports = db.rows("""SELECT r.created_at, r.kind, coalesce(p.school, q.school) k FROM reports r
        LEFT JOIN posts p ON r.kind = 'post' AND p.id = r.target_id
        LEFT JOIN comments c ON r.kind = 'comment' AND c.id = r.target_id LEFT JOIN posts q ON q.id = c.post_id
        WHERE r.created_at > ? ORDER BY r.created_at""", (seen.get("report", ""),))
    if reports:
        lines.append(f"게시판 신고 {len(reports)}건: {count([{'k': names.get(r['k'], '알 수 없음')} for r in reports])}")
    changed = sorted((s["school"], s["url"]) for s in watch.status() if s["state"] == "changed")
    mark = hashlib.sha256(json.dumps(changed).encode()).hexdigest() if changed else ""
    if changed and mark != seen.get("sources"):
        lines.append(f"규정이나 일정의 출처가 바뀐 곳 {len(changed)}곳: " + ", ".join(sorted({s for s, _ in changed})))
    return lines, {"inquiry": requests[-1]["id"] if requests else seen.get("inquiry", 0),
                   "report": reports[-1]["created_at"] if reports else seen.get("report", ""), "sources": mark}


def send_digest() -> bool:
    """보냈으면 True. 실패하면 표시를 남기지 않아 다음 날 다시 보낸다."""
    to = os.environ.get("ADMIN_EMAIL")
    if not to or mailer.mode() != "smtp":
        return False
    lines, seen = collect()
    if not lines:
        return False
    body = "확인할 일이 있습니다.\n\n" + "\n".join(f"- {x}" for x in lines) + f"\n\n운영자 화면: {origin()}/admin\n"
    try:
        mailer.send(to, f"확인할 일 {len(lines)}가지", body)
    except Exception:
        log.exception("운영자 알림 메일 발송 실패")
        return False
    with db.connect() as c:
        c.execute("INSERT OR REPLACE INTO meta VALUES ('notified', ?)", (json.dumps(seen),))
    return True
