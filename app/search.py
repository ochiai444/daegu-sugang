"""민원 기록 검색. 한글 글자 2-gram 기반 BM25라 형태소 분석기가 필요 없다."""
import math
import re
from collections import Counter

from app.schools import BOOST, KEYWORDS

_K1, _B = 1.5, 0.75


def _tokens(text: str) -> list[str]:
    out = []
    for word in re.findall(r"[가-힣]+|[a-z0-9+]+", text.lower()):
        if "가" <= word[0] <= "힣" and len(word) > 1:
            out += [word[i:i + 2] for i in range(len(word) - 1)]
        else:
            out.append(word)
    return out


class SearchIndex:
    def __init__(self, records: list[dict]):
        self.records = records
        # 질문끼리 비슷할 때 가장 잘 맞으므로 질문에 가중치를 둔다
        self._docs = [Counter(_tokens(f"{r['category']} {r['question']} {r['question']} {r['answer']}"))
                      for r in records]
        self._lengths = [sum(d.values()) for d in self._docs]
        self._avg = sum(self._lengths) / len(records) if records else 1
        self._df = Counter(t for d in self._docs for t in d)

    def search(self, query: str, k: int = 5) -> list[dict]:
        n = len(self.records)
        said = query.replace(" ", "")
        hinted = {c for c, words in KEYWORDS.items() if any(w in said for w in words)}
        scored = []
        for record, doc, length in zip(self.records, self._docs, self._lengths):
            score = 0.0
            for t in set(_tokens(query)):
                if tf := doc.get(t):
                    idf = math.log(1 + (n - self._df[t] + 0.5) / (self._df[t] + 0.5))
                    score += idf * tf * (_K1 + 1) / (tf + _K1 * (1 - _B + _B * length / self._avg))
            if record["category"] in hinted:
                score += BOOST
            if score > 0:
                scored.append((score, record))
        scored.sort(key=lambda x: (-x[0], x[1]["id"]))
        return [{**r, "score": round(s, 3)} for s, r in scored[:k]]
