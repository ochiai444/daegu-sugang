import os
import re


def on_vercel() -> bool:
    return os.environ.get("VERCEL") == "1"


def public() -> bool:
    """인터넷에 공개된 실행인가. Vercel에서는 항상 그렇다."""
    return on_vercel() or os.environ.get("PUBLIC") == "1"


def chat_ready() -> bool:
    """Vercel에는 ant 로그인이 없으므로 API 키가 있어야 챗봇을 보여준다."""
    return not on_vercel() or bool(os.environ.get("GEMINI_API_KEY") or os.environ.get("ANTHROPIC_API_KEY"))


def ai_provider() -> str:
    """gemini 또는 claude. 직접 정하지 않으면 Gemini 키가 있을 때 Gemini를 쓴다."""
    return os.environ.get("LLM_PROVIDER") or ("gemini" if os.environ.get("GEMINI_API_KEY") else "claude")


def ai_notice() -> str:
    """개인정보 안내에 쓰는 설명. 실제로 쓰는 서비스와 요금제에 맞춘다."""
    if ai_provider() == "claude":
        return "미국 Anthropic의 Claude API로 전송됩니다. Anthropic은 이 내용을 30일간 보관합니다."
    if os.environ.get("GEMINI_PAID") == "1":
        return "Google의 Gemini API로 전송됩니다. 대화가 Google 서버에 저장되지 않도록 요청합니다."
    return ("Google의 Gemini API(무료 요금제)로 전송됩니다. Google은 무료 요금제로 받은 질문과 답변을 제품 개선에 사용할 수 있고, "
            "사람이 검토할 수도 있습니다. 이름, 학번처럼 본인을 알 수 있는 내용은 절대 적지 마세요.")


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
