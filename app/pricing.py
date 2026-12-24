"""토큰 사용량과 비용 계산.

단가는 2026-12 기준 직접 API 가격(USD / 100만 토큰)이다.
변경 여부 확인: https://platform.claude.com/docs/en/about-claude/pricing, https://ai.google.dev/gemini-api/docs/pricing
Gemini 무료 요금제에서는 실제로 청구되지 않지만, 하루 한도를 지키도록 유료 단가로 환산해 기록한다.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class Price:
    input: float
    output: float
    cache_read: float
    cache_write: float  # 5분 캐시


PRICES = {
    "claude-opus-5-6": Price(4.00, 20.00, 0.20, 5.00),
    "claude-sonnet-5-6": Price(2.00, 10.00, 0.10, 2.50),
    # 프롬프트 10만 토큰 이하 단가. 이 챗봇의 요청은 수천 토큰 수준이다.
    "claude-haiku-5-5": Price(0.10, 0.50, 0.01, 0.125),
    "gemini-helium": Price(1.50, 7.50, 0.075, 0),
    "gemini-4-hydrogen": Price(1.50, 7.50, 0.075, 0),
    "gemini-3.6-flash": Price(1.50, 7.50, 0.075, 0),
    "gemini-3.5-flash-lite": Price(0.30, 2.50, 0.03, 0),
    "gemini-3.1-flash-lite": Price(0.25, 1.50, 0.025, 0),
}


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    cost_usd: float | None = 0.0  # 단가를 모르는 모델이 섞이면 None


def cost(model: str, input_tokens: float, output_tokens: float,
         cache_read: float = 0, cache_write: float = 0) -> float | None:
    p = PRICES.get(model)
    if p is None:
        return None
    return (input_tokens * p.input + output_tokens * p.output
            + cache_read * p.cache_read + cache_write * p.cache_write) / 1_000_000


def from_response(response) -> Usage:
    """응답의 usage를 합산한다. 대체 모델이 실행됐으면 시도별로 나눠 계산한다."""
    total = Usage()
    for part in getattr(response.usage, "iterations", None) or [response.usage]:
        model = getattr(part, "model", None) or response.model
        i, o = part.input_tokens, part.output_tokens
        r, w = part.cache_read_input_tokens or 0, part.cache_creation_input_tokens or 0
        total.input_tokens += i
        total.output_tokens += o
        total.cache_read_tokens += r
        total.cache_write_tokens += w
        c = cost(model, i, o, r, w)
        total.cost_usd = None if c is None or total.cost_usd is None else total.cost_usd + c
    return total
