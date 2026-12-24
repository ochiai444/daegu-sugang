"""대구경북 수강신청 길잡이 CLI."""
import argparse
import json
import sys
from uuid import uuid4

import anthropic

from app import schools, service
from app.gemini import GeminiError

FORWARDED = {"import": "학교 규정 CSV 가져오기", "eval": "골든셋 평가", "cost": "월 토큰 비용 추정"}


def api_error(e: Exception) -> str:
    if "credit balance" in str(e):
        return "Console 조직에 API 크레딧이 없습니다. https://platform.claude.com 의 Billing에서 충전해 주세요. 검색(sugang search)은 크레딧 없이 됩니다."
    if isinstance(e, anthropic.AuthenticationError) or "authentication method" in str(e):
        return "로그인이 필요합니다: ant auth login (또는 ANTHROPIC_API_KEY 설정)"
    return f"답변을 만들지 못했습니다: {e}"


def answer(session: str, school: dict, question: str, as_json: bool) -> bool:
    try:
        _, r = service.respond(session, school, question)
    # 로그인 정보가 없으면 SDK가 TypeError를 낸다
    except (anthropic.AnthropicError, GeminiError, json.JSONDecodeError, TypeError) as e:
        print(api_error(e), file=sys.stderr)
        return False
    if as_json:
        print(json.dumps({"status": r.status, "answer": r.answer, "source_ids": [s["id"] for s in r.sources],
                          "model": r.model, "usage": vars(r.usage)}, ensure_ascii=False))
        return True
    print(r.answer)
    for s in r.sources:
        print(f"  참고: [{s['id']}] {s['question']} ({s['answered_on']})\n        {s['source']}")
    u = r.usage
    spent = "단가 없음" if u.cost_usd is None else f"${u.cost_usd:.5f}"
    print(f"  {r.status}, 입력 {u.input_tokens + u.cache_read_tokens + u.cache_write_tokens} / 출력 {u.output_tokens} 토큰, {spent}")
    return True


def ask(a) -> int:
    session = str(uuid4())
    if a.question:
        return 0 if answer(session, a.school, " ".join(a.question), a.json) else 1
    print("질문을 입력하세요. 끝내려면 빈 줄에서 Enter를 누르세요.")
    while True:
        try:
            question = input("> ").strip()
        except (EOFError, KeyboardInterrupt):
            return 0
        if not question:
            return 0
        answer(session, a.school, question, a.json)


def search(a) -> int:
    found = service.search(a.school, " ".join(a.query), a.limit)
    if a.json:
        print(json.dumps(found, ensure_ascii=False, indent=1))
    else:
        for r in found:
            print(f"[{r['id']}] {r['category']} | {r['question']} ({r['answered_on']})\n    {r['answer']}\n    {r['source']}")
        if not found:
            print("맞는 규정이 없습니다.")
    return 0


def list_schools(a) -> int:
    for s in service.school_list():
        n = sum(s["rules"].values())
        print(f"{s['name']} ({s['city']}): {f'규정 {n}건' if n else '규정 확인 전'}  {s['url']}")
    return 0


def school(text: str) -> dict:
    found = schools.find(text)
    if not found:
        raise argparse.ArgumentTypeError(f"'{text}'을(를) 하나로 찾지 못했습니다. sugang schools로 이름을 확인하세요.")
    return found


def watch(a) -> int:
    from app import watch as w
    r = w.run()
    print(f"출처 {r['checked']}곳 확인: 변경 {r['changed']}, 접속 실패 {r['errors']}")
    for s in w.status():
        if s["state"] == "changed":
            print(f"\n[변경] {s['school']} {s['url']}")
            for mark, lines in (("-", s["removed"]), ("+", s["added"])):
                for line in lines:
                    print(f"  {mark} {line}")
        elif s["state"] == "error":
            print(f"\n[실패] {s['school']} {s['url']}\n  {s['error']}")
    return 0


def reset_user(a) -> int:
    """비밀번호를 잊은 회원의 계정을 지워 같은 학번으로 다시 가입할 수 있게 한다."""
    from app import accounts
    user = accounts.find(accounts.number_hash(a.school, a.number))
    if not user:
        print("가입되지 않은 학번입니다.", file=sys.stderr)
        return 1
    if input(f"{user['nickname']} 계정과 쓴 글을 모두 지웁니다. 계속하려면 y: ").strip().lower() != "y":
        return 1
    accounts.delete(user["id"])
    print("지웠습니다.")
    return 0


def verify_user(a) -> int:
    """학교 이메일이 없는 학생을 운영자가 직접 확인했을 때 쓴다."""
    from app import db
    with db.connect() as c:
        done = c.execute("UPDATE users SET verified = 1 WHERE nickname = ?", (a.nickname,)).rowcount
    print(f"{a.nickname}: 인증 처리했습니다." if done else "없는 별명입니다.")
    return 0 if done else 1


def db_check(a) -> int:
    """연결된 DB가 이 앱에서 쓰는 SQL을 모두 처리하는지 확인한다. 시험한 내용은 남기지 않는다."""
    from app import db
    where = "Turso" if db.remote() else f"파일 {db.path()}"
    db.rows("SELECT 1")
    checks = {
        "표 만들기": "SELECT count(*) FROM users",
        "횟수 세기": "INSERT INTO limits VALUES ('db-check', 1, 0) ON CONFLICT(key) DO UPDATE SET n = n + 1 RETURNING n",
        "중복 무시": "INSERT OR IGNORE INTO meta VALUES ('db-check', '1')",
        "바꿔 넣기": "INSERT OR REPLACE INTO meta VALUES ('db-check', '2')",
        "날짜 계산": "SELECT datetime('now', '-30 days'), date('now', '+9 hours')",
        "묶기": "SELECT group_concat(value, ', ') FROM meta",
        "본인 글 표시": "SELECT p.user_id IS NULL mine FROM posts p LIMIT 1",
        "집계": "SELECT coalesce(sum(cost_usd IS NULL), 0) FROM turns",
    }
    bad = 0
    for name, sql in checks.items():
        try:
            with db.connect() as c:
                c.execute(sql)
                raise ZeroDivisionError  # 일부러 되돌린다
        except ZeroDivisionError:
            pass
        except Exception as e:
            bad += 1
            print(f"실패: {name}: {e}")
    left = db.rows("SELECT 1 FROM limits WHERE key = 'db-check' UNION ALL SELECT 1 FROM meta WHERE key = 'db-check'")
    if left:
        bad += 1
        print("실패: 되돌리기가 동작하지 않습니다.")
    print(f"{where}: {'문제없음' if not bad else f'{bad}개 실패'}")
    return 1 if bad else 0


def serve(a) -> int:
    import uvicorn
    uvicorn.run("app.main:app", port=a.port)
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    for stream in (sys.stdout, sys.stderr):
        if not stream.isatty() and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")  # 파이프로 넘길 때 한글이 cp949로 깨지지 않게 한다

    # 나머지 옵션은 각 스크립트가 직접 해석한다
    if argv and argv[0] in FORWARDED:
        if argv[0] == "import":
            from scripts.import_records import main as run
        elif argv[0] == "eval":
            from eval.run_eval import main as run
        else:
            from scripts.estimate_cost import main as run
        run(argv[1:])
        return 0

    p = argparse.ArgumentParser(prog="sugang", description=__doc__)
    sub = p.add_subparsers(required=True, metavar="명령")
    c = sub.add_parser("ask", help="AI 챗봇에게 질문 (API 사용). 질문을 생략하면 대화 모드")
    c.add_argument("-s", "--school", type=school, required=True, help="학교 이름이나 줄임말")
    c.add_argument("question", nargs="*")
    c.add_argument("--json", action="store_true")
    c.set_defaults(run=ask)
    c = sub.add_parser("search", help="학교 규정 검색 (무료)")
    c.add_argument("-s", "--school", type=school, required=True, help="학교 이름이나 줄임말")
    c.add_argument("query", nargs="+")
    c.add_argument("--limit", type=int, default=5)
    c.add_argument("--json", action="store_true")
    c.set_defaults(run=search)
    c = sub.add_parser("schools", help="학교 목록")
    c.set_defaults(run=list_schools)
    c = sub.add_parser("watch", help="출처 페이지 변경 확인")
    c.set_defaults(run=watch)
    c = sub.add_parser("reset-user", help="비밀번호를 잊은 회원 계정 삭제")
    c.add_argument("-s", "--school", type=school, required=True)
    c.add_argument("number", help="학번")
    c.set_defaults(run=reset_user)
    c = sub.add_parser("db-check", help="DB 연결과 호환성 확인")
    c.set_defaults(run=db_check)
    c = sub.add_parser("verify-user", help="학교 이메일이 없는 회원을 직접 인증 처리")
    c.add_argument("nickname", help="별명. 예: '경북대 1234'")
    c.set_defaults(run=verify_user)
    c = sub.add_parser("serve", help="웹 화면 실행")
    c.add_argument("--port", type=int, default=8000)
    c.set_defaults(run=serve)
    for name, text in FORWARDED.items():
        sub.add_parser(name, help=text)
    a = p.parse_args(argv)
    try:
        return a.run(a)
    except service.NoRecords as e:
        print(e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
