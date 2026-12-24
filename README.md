# 대구경북 수강신청 길잡이

대구·경북 4년제 대학생이 자기 학교를 고르면, 그 학교의 공식 규정으로 수강신청이 막힌 이유와 해결 방법을 찾아줍니다.
학교 공식 서비스가 아닙니다.

- 사이트: https://daegu-sugang.vercel.app
- 데모 영상(62초, 챗봇 포함): https://github.com/ochiai444/daegu-sugang/releases/download/showcase-demo/demo.webm
- 발표자료: [slides.html](slides.html)을 내려받아 브라우저로 엽니다. ←/→로 넘기고 N으로 대본을 봅니다.

- 4년제 22곳 중 21곳은 공식 안내에서 확인한 규정이 있고, 모든 규정에 출처 링크가 붙어 있습니다.
- AI 챗봇(Google Gemini)은 고른 학교의 규정만 근거로 답하고, 근거가 된 규정 원문과 출처를 함께 보여줍니다. AI라서 틀릴 수 있으니 원문을 확인하세요.
- 규정을 확인하지 못한 학교와 항목은 추측하지 않고 홈페이지와 학교에 보낼 문의글을 안내합니다.

## 실행 (PowerShell)

```powershell
uv sync
uv run sugang import
$env:ADMIN_USER = "원하는 아이디"
$env:ADMIN_PASSWORD = "원하는 비밀번호"
uv run sugang serve
```

학생 화면은 http://127.0.0.1:8000, 운영자 화면은 http://127.0.0.1:8000/admin 입니다. `ADMIN_USER`를 설정하지 않으면 아이디는 검사하지 않습니다.

학교 선택, 막힌 곳 찾기, 검색은 무료입니다. 챗봇만 AI API를 씁니다. Google AI Studio에서 만든 `GEMINI_API_KEY`를 설정하면 Gemini, 없으면 Claude를 씁니다. 쓸 수 없으면 챗봇은 가까운 규정을 대신 보여줍니다.

```powershell
ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart
```

환경변수: `CHAT_DAILY_USD`(챗봇 하루 비용 한도, 기본 1달러), `SITE_NAME`(사이트 이름), `CHATBOT_MODEL`(기본 Gemini는 `gemini-3.5-flash-lite`, Claude는 `claude-opus-5-6`), `CHATBOT_MODE=demo`(API 없이 화면 확인)

## CLI, MCP, Skill

```powershell
uv run sugang schools
uv run sugang search -s 경북대 "정원이 찼어요"     # 무료
uv run sugang ask -s 경북대 "정원이 찼는데 어떡해요?"  # API 과금
```

- **MCP:** `.mcp.json`에 등록되어 있습니다. 이 폴더에서 Claude Code를 새로 시작하고 `sugang` 서버를 승인하세요. 도구는 `list_schools`, `search_rules`, `list_open_requests`, `usage_summary`이며 모두 읽기 전용입니다.
- **Skill:** Claude Code에서 `/sugang 계명대인데 교양 증원 되나요?`처럼 부릅니다. 답변은 Claude Code가 쓰므로 Console 크레딧이 들지 않습니다.

## 회원과 게시판

- 대학, 학번, 이 사이트용 비밀번호로 가입합니다. 이메일 인증을 켜면 학교 이메일로 인증한 회원만 글을 쓸 수 있습니다.
- 이메일 인증은 그 학교 메일 주소를 쓸 수 있다는 뜻입니다. 입력한 학번이 본인 것인지, 재학 중인지까지 보장하지는 않습니다.
- 학교별 메일 도메인은 `data/schools.json`의 `email_domains`입니다. 하위 도메인도 받습니다.
- 학교 이메일이 없는 학생은 직접 확인한 뒤 `uv run sugang verify-user "경북대 1234"`로 처리합니다.
- 학번은 `data/secret.key`로 만든 해시만 저장합니다. 이 파일을 잃어버리면 기존 회원이 로그인할 수 없으니 DB와 함께 백업하세요.
- 인증한 회원은 로그인 창에서 학교 이메일로 비밀번호를 다시 정합니다. 인증하지 않은 회원은 `uv run sugang reset-user -s 경북대 학번`으로 계정을 지우면 다시 가입할 수 있습니다. 본인인지 먼저 확인하세요.
- 게시판은 학교별입니다. 신고가 3건 쌓이면 자동으로 숨기고, 운영자 화면에서 공개·삭제·정지를 정합니다.

## 설정 파일과 메일 발송

`.env.example`을 `.env`로 복사해 값을 채우고 `uv run --env-file .env sugang serve`로 실행합니다. `.env`는 git에 올라가지 않습니다.

- 시험: `MAIL_MODE=test`. 메일을 보내지 않고 화면에 인증번호를 보여주므로 이 PC에서만 쓰세요.
- 실제 발송: `MAIL_MODE=smtp`. 학생에게 보내는 주소가 그대로 보이므로 개인 메일 대신 전용 계정을 만들고, 계정 비밀번호가 아닌 **앱 비밀번호**를 넣으세요.

## 일정과 출처 변경 확인

- 다가오는 일정은 `data/schedules.csv`, 새 일정이 없는 학교의 지난 일정은 `data/past_schedules.csv`에 있습니다. 새 일정이 나오면 앞의 파일에만 추가하면 지난 일정 대신 표시됩니다. 고친 뒤 서버를 다시 시작하세요.
- 학점 계산 기준과 체크리스트는 `data/tools.json`에 있습니다. 규정을 고칠 때 `credits`와 `source`도 함께 맞추세요.
- `uv run sugang watch`가 규정과 일정의 출처 페이지를 이전 내용과 비교합니다. 서버도 7일마다 자동으로 확인합니다. 끄려면 `WATCH=0`을 설정하세요.

## 학교 규정 추가와 수정

`data/school_rules.csv`를 고치고 `uv run sugang import`를 실행합니다. 학교 공식 페이지의 원문을 확인한 내용만 넣고 출처를 적으세요. 출처가 없는 행은 가져오지 않습니다. 학교 목록은 `data/schools.json`입니다.

규정은 2026-12-24에 확인했습니다. **매 학기 수강신청 전에 다시 확인해야 합니다.** 경북대는 2027학년도 1학기부터 신청학점과 학점이월 기준이 바뀔 예정이라고 안내하고 있습니다.

## 평가와 비용

```powershell
uv run sugang eval --retrieval-only   # 무료
uv run sugang eval                    # API 과금
uv run sugang cost --per-month 10000 --input 1500 --cached 1200 --output 400
```

골든셋(`eval/golden.jsonl`) 한 줄은 학교, 질문, 기대 처리(`status`), 정답 분류(`category`), 답변에 있어야 할 사실(`facts`)입니다. 41문항이라 몇 % 차이는 우연일 수 있으니 출력되는 95% 구간을 함께 보세요.

2026-12-24 결과:

| 대상 | 결과 | 채점 방법 |
|---|---|---|
| 규정 검색 | 36 / 36 | 맞는 분류가 상위 3개 안에 있는지 자동 확인 |
| 챗봇 답변(`gemini-3.5-flash-lite`) | 40 / 41 | Claude로 답변을 규정과 하나씩 대조 |

틀린 1개는 규정에 없는 예외를 덧붙인 답변이었습니다. 그 뒤 지시문을 고쳐 해당 문항을 포함한 10문항만 다시 확인했습니다. 문항은 직접 만든 것이라 실제 학생 질문에서는 결과가 낮아질 수 있습니다.

Gemini 무료 요금제에는 사용량 제한이 있고, 질문과 답변이 Google의 서비스 개선에 쓰일 수 있습니다. 붐비면 예비 모델(`gemini-3.1-flash-lite`)로 답합니다.

## 보호 장치

| 항목 | 기준 | 위치 |
|---|---|---|
| 챗봇 횟수 | IP당 1분 20회, 하루 300회 | `app/guard.py` |
| 검색, 제보 횟수 | IP당 검색 1분 120회, 제보 10분 10회 | `app/guard.py` |
| 챗봇 비용 | 하루 1달러 (`CHAT_DAILY_USD`) | `app/guard.py` |
| 운영자 로그인 | IP당 15분에 10회 실패하면 차단 | `app/guard.py` |
| 기록 삭제 | 대화 내용 30일, 제보 90일 뒤 자동 삭제 | `app/guard.py` |
| 개인정보 안내, 내 기록 지우기 | `/privacy` | `app/static/privacy.html` |

기준을 바꾸면 `/privacy`의 안내도 함께 고치세요.

## Vercel에 배포하기

Vercel에서는 파일에 저장할 수 없어 DB는 [Turso](https://turso.tech)(클라우드 SQLite)를 씁니다. 코드는 `TURSO_DATABASE_URL`이 있으면 Turso, 없으면 `data/chatbot.db`를 씁니다.

1. Turso에서 데이터베이스를 만듭니다. Vercel 서버가 서울(`icn1`)에 있으므로 가까운 아시아 지역을 고릅니다. 엔진을 고를 수 있으면 libSQL을 고릅니다.
2. `.env.production` 파일에 아래 값을 적습니다. 이 파일은 git과 Vercel에 올라가지 않습니다.

| 이름 | 필수 | 내용 |
|---|---|---|
| `TURSO_DATABASE_URL`, `TURSO_AUTH_TOKEN` | 예 | Turso 화면에서 복사 |
| `APP_SECRET` | 예 | 32자 이상 임의 문자열. **나중에 바꾸면 회원이 모두 로그인할 수 없습니다** |
| `CRON_SECRET` | 예 | 16자 이상 임의 문자열. 매일 아침 8시대 기록 정리, 출처 확인, 운영자 알림에 사용 |
| `ADMIN_USER`, `ADMIN_PASSWORD` | 예 | 비밀번호는 8자 이상. 짧으면 운영자 화면이 열리지 않음 |
| `MAIL_MODE=smtp`, `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD` | 아니요 | 없으면 게시판은 읽기만 됨 |
| `ADMIN_EMAIL` | 아니요 | 새 제보, 신고, 규정 변경이 있으면 하루 한 번 알림을 받을 주소. 메일 설정이 필요함 |
| `GEMINI_API_KEY` 또는 `ANTHROPIC_API_KEY` | 아니요 | 둘 다 없으면 챗봇 버튼이 숨겨짐. 둘 다 있으면 Gemini를 씀(`LLM_PROVIDER=claude`로 변경) |
| `GEMINI_PAID=1` | 아니요 | Gemini 유료 요금제를 쓸 때 설정. 개인정보 안내 문구가 바뀜 |

임의 문자열 만들기: `python -c "import secrets; print(secrets.token_hex(32))"`

3. DB를 확인합니다: `uv run --env-file .env.production sugang db-check`
4. `vercel link`로 프로젝트를 만들고, 같은 값을 Vercel 프로젝트 설정의 Environment Variables(Production)에 넣습니다.
5. `vercel deploy --prod`로 배포합니다. GitHub 저장소를 연결했다면 `master`에 올릴 때마다 자동으로 배포됩니다. **새 프로젝트의 첫 배포는 `--prod`가 없어도 바로 공개됩니다.**

학교 규정과 일정은 CSV를 고치고 다시 배포하면 자동으로 반영됩니다. 회원 관리 명령은 `uv run --env-file .env.production sugang verify-user "경북대 1234"`처럼 실행합니다.

## 다른 서버에 공개할 때

`PUBLIC=1`을 설정하고 HTTPS 프록시 뒤에서 프로세스 하나로 실행합니다. 프록시가 다른 컴퓨터에 있으면 `FORWARDED_ALLOW_IPS`에 그 주소를 넣어야 IP별 제한이 제대로 동작합니다.
