"""학교 이메일 인증번호 발송.

MAIL_MODE=smtp  실제 발송. SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASSWORD, MAIL_FROM(선택)
MAIL_MODE=test  발송하지 않고 화면에 인증번호를 보여준다. 이 PC에서 시험할 때만 쓴다.
설정하지 않으면 이메일 인증을 쓰지 않는다.
"""
import os
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr


def mode() -> str:
    return os.environ.get("MAIL_MODE", "")


def missing() -> list[str]:
    return [k for k in ("SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD") if not os.environ.get(k)]


def send_code(to: str, code: str) -> None:
    site = _site()
    send(to, f"인증번호 {code}", f"인증번호: {code}\n\n10분 안에 사이트에 입력해 주세요.\n"
         "직접 요청하지 않았다면 이 메일을 무시하세요. 인증번호를 다른 사람에게 알려주지 마세요.\n\n"
         f"{site}는 학생이 만든 비공식 서비스이며 학교가 보낸 메일이 아닙니다.\n")


def _site() -> str:
    return os.environ.get("SITE_NAME", "대구경북 수강신청 길잡이")


def send(to: str, subject: str, body: str) -> None:
    m = EmailMessage()
    m["Subject"] = f"[{_site()}] {subject}"
    m["From"] = formataddr((_site(), os.environ.get("MAIL_FROM") or os.environ["SMTP_USER"]))
    m["To"] = to
    m.set_content(body)
    host, port, context = os.environ["SMTP_HOST"], int(os.environ.get("SMTP_PORT", "465")), ssl.create_default_context()
    if port == 465:
        server = smtplib.SMTP_SSL(host, port, timeout=20, context=context)
    else:
        server = smtplib.SMTP(host, port, timeout=20)
    with server:
        if port != 465:
            server.starttls(context=context)
        server.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
        server.send_message(m)
