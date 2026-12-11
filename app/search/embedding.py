"""임베딩. (Day030 임베딩 모델 비교)

기본값은 API 키 없이 동작하는 '해시 임베딩'이다. 토큰을 해시로 768차원에 흩뿌려 정규화한다.
의미를 이해하지는 못하지만 결과가 항상 같아 실습·테스트·평가가 흔들리지 않는다.
실제 서비스에서는 embed() 를 가진 클래스만 바꿔 끼우면 된다(인터페이스 동일).

비교용 변형(eval/compare.py):
- word   : 어절만
- bigram : 어절 + 한글 2-gram — 조사 문제를 보완한다
- synonym: bigram + 현장 동의어 — '외장재'와 '외벽 마감재', '콘크리트 붓기'와 '타설'을 가깝게 만든다(운영 기본값)
"""
from __future__ import annotations

import hashlib
import math

from .textutil import tokens, words

SYNONYMS = {
    "타설": "pour", "콘크리트": "pour", "붓": "pour", "레미콘": "pour",
    "외벽": "facade", "외장": "facade", "마감재": "facade", "패널": "facade", "화강석": "facade",
    "크레인": "crane", "인양": "crane", "와이어로프": "crane",
    "연기": "change", "변경": "change", "바꾸": "change", "재변경": "change", "미루": "change", "대체": "change",
    "결정": "decide", "확정": "decide", "정했": "decide", "합의": "decide",
    "보류": "hold", "미정": "hold", "검토 후": "hold",
    "할 일": "todo", "조치": "todo", "제출": "todo", "기한": "todo",
    "비가": "rain", "비 오": "rain", "우천": "rain", "강우": "rain", "강수": "rain",
    "야간": "night", "소음": "night", "민원": "night",
    "안전": "safety", "추락": "safety", "방호망": "safety", "비계": "safety",
    "공사비": "cost", "증액": "cost", "기성": "cost", "절감": "cost", "정산": "cost",
}


class HashEmbedder:
    def __init__(self, mode: str = "synonym", dim: int = 768):
        self.mode, self.dim = mode, dim
        self.name = f"hash-{mode}-{dim} (mock)"

    def _idx(self, tok: str) -> tuple[int, float]:
        h = hashlib.md5(tok.encode("utf-8")).digest()
        return int.from_bytes(h[:4], "little") % self.dim, (1.0 if h[4] % 2 else -1.0)

    def embed(self, text: str) -> list[float]:
        toks = words(text) if self.mode == "word" else tokens(text)
        if self.mode == "synonym":
            low = text.lower()
            toks += [f"@{v}" for k, v in SYNONYMS.items() if k in low]
        vec = [0.0] * self.dim
        for t in toks:
            i, sign = self._idx(t)
            vec[i] += sign * (0.5 if t.startswith("#") else 1.0)
        norm = math.sqrt(sum(x * x for x in vec)) or 1.0
        return [x / norm for x in vec]


def cosine(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b))
