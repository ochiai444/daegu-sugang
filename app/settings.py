import os
import re


def on_vercel() -> bool:
    return os.environ.get("VERCEL") == "1"


def public() -> bool:
    """인터넷에 공개된 실행인가. Vercel에서는 항상 그렇다."""
    return on_vercel() or os.environ.get("PUBLIC") == "1"


def chat_ready() -> bool:
    """Vercel에는 ant 로그인이 없으므로 API 키가 있어야 챗봇을 보여준다."""
    return not on_vercel() or bool(os.environ.get("ANTHROPIC_API_KEY"))


def origin(request=None) -> str:
    """사이트 주소. 미리보기 그림과 메일의 링크에 쓴다."""
    if url := os.environ.get("SITE_URL"):
        return url.rstrip("/")
    if host := os.environ.get("VERCEL_PROJECT_PRODUCTION_URL"):
        return f"https://{host}"
    host = request.headers.get("host", "") if request else ""
    if re.fullmatch(r"[A-Za-z0-9.-]+(:[0-9]+)?", host):
        return f"{'https' if on_vercel() else request.url.scheme}://{host}"
    return "http://127.0.0.1:8000"
