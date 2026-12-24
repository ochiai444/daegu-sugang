"""학교별 수강신청 규정 CSV를 가져온다. 기존 규정은 모두 교체된다.

  uv run sugang import                      # data/school_rules.csv
  uv run sugang import 파일.csv --preview   # 저장하지 않고 확인

열: 학교, 분류, 질문, 답변, 기준, 출처. 학교와 분류는 app/schools.py와 data/schools.json에 있는 이름을 쓴다.
"""
import argparse
import csv
import hashlib
import io
from pathlib import Path

from app import db
from app.schools import SYMPTOMS, find

DEFAULT = db.ROOT / "data" / "school_rules.csv"
COLUMNS = ("학교", "분류", "질문", "답변", "기준", "출처")


def read_csv(path: Path) -> list[dict]:
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp949")  # 한글 엑셀에서 저장한 CSV
    return list(csv.DictReader(io.StringIO(text)))


def convert(rows: list[dict]) -> list[dict]:
    """잘못된 행이 하나라도 있으면 줄 번호와 함께 멈춘다. 출처 없는 규정은 받지 않는다."""
    if rows and (missing := set(COLUMNS) - rows[0].keys()):
        raise SystemExit(f"CSV에 없는 열: {', '.join(sorted(missing))}")
    records, errors = [], []
    for i, row in enumerate(rows, 1):
        school, category, question, answer, basis, source = ((row[c] or "").strip() for c in COLUMNS)
        found = find(school)
        if not found:
            errors.append(f"{i}번째 규정: 목록에 없는 학교 '{school}'")
        elif category not in SYMPTOMS:
            errors.append(f"{i}번째 규정: 없는 분류 '{category}'")
        elif not (question and answer and basis and source.startswith("https://")):
            errors.append(f"{i}번째 규정: 질문, 답변, 기준, 출처(https://)가 모두 필요합니다")
        else:
            records.append({"id": i, "school": found["name"], "category": category, "question": question,
                            "answer": answer, "answered_on": basis, "source": source})
    if errors:
        raise SystemExit("\n".join(errors))
    return records


def sync() -> None:
    """기본 CSV가 마지막으로 반영한 것과 다르면 자동으로 다시 반영한다. 배포한 뒤 따로 import하지 않아도 된다."""
    version = hashlib.sha256(DEFAULT.read_bytes()).hexdigest()
    if db.meta("rules") != version:
        db.replace_records(convert(read_csv(DEFAULT)), version)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("csv", type=Path, nargs="?", default=DEFAULT)
    p.add_argument("--preview", action="store_true", help="저장하지 않고 출력")
    a = p.parse_args(argv)
    records = convert(read_csv(a.csv))
    if a.preview:
        for r in records:
            print(f"[{r['id']}] {r['school']} {r['category']} | {r['question']}\n    {r['answer']}")
    elif not records:
        raise SystemExit("가져올 규정이 없습니다. 기존 규정은 그대로 둡니다.")
    else:
        # 다른 파일을 가져왔다면 기본 CSV가 바뀔 때까지 유지한다
        db.replace_records(records, hashlib.sha256(DEFAULT.read_bytes()).hexdigest())
    print(f"{'확인' if a.preview else '저장'}: 학교 {len({r['school'] for r in records})}곳, 규정 {len(records)}건")


if __name__ == "__main__":
    main()
