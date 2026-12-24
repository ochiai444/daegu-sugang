"""월 토큰 비용을 추정한다.

  실측 평균 사용:  uv run python -m scripts.estimate_cost --per-month 10000
  직접 입력:       uv run python -m scripts.estimate_cost --per-month 10000 --input 1500 --output 400 --cached 1200

--input은 캐시되지 않은 입력, --cached는 캐시에서 읽은 입력이다. 둘을 더한 값이 전체 입력이다.
"""
import argparse

from app import db
from app.pricing import PRICES, cost


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--per-month", type=int, required=True, help="월 질문 수")
    p.add_argument("--input", type=float)
    p.add_argument("--output", type=float)
    p.add_argument("--cached", type=float, default=0)
    p.add_argument("--krw", type=float, help="원/달러 환율. 넣으면 원화도 출력")
    a = p.parse_args(argv)

    written = 0
    if a.input is not None and a.output is not None:
        inp, out, cached, basis = a.input, a.output, a.cached, "직접 입력한 값"
    else:
        r = db.rows("SELECT count(*) n, avg(input_tokens) i, avg(output_tokens) o, avg(cache_read_tokens) r, "
                    "avg(cache_write_tokens) w FROM turns WHERE model != 'demo'")[0]
        if not r["n"]:
            raise SystemExit("실측 기록이 없습니다. --input과 --output을 넣거나 챗봇을 Claude 모드로 먼저 사용해 주세요.")
        inp, out, cached, written, basis = r["i"], r["o"], r["r"], r["w"], f"실측 {r['n']}건 평균"

    print(f"기준: {basis}\n질문 1건: 입력 {inp:.0f} + 캐시 읽기 {cached:.0f} + 캐시 쓰기 {written:.0f}, 출력 {out:.0f} 토큰")
    print(f"월 {a.per_month:,}건\n")
    for model in PRICES:
        one = cost(model, inp, out, cached, written)
        won = f"  (약 {one * a.per_month * a.krw:,.0f}원)" if a.krw else ""
        print(f"{model:20} 건당 ${one:.5f}   월 ${one * a.per_month:,.2f}{won}")
    print("\n같은 토큰 수로 비교한 값입니다. 모델마다 출력 길이가 달라 실제 비용은 다를 수 있습니다.")


if __name__ == "__main__":
    main()
