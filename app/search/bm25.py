"""BM25 키워드 검색 직접 구현. (Day031 하이브리드 검색의 키워드 축)

벡터 검색이 놓치는 'VPN', '1on1', 'PR', '코어타임' 같은 정확한 약어·사내 용어를 잡는다.
"""
from __future__ import annotations

import math
from collections import Counter

from .textutil import tokens


class BM25:
    def __init__(self, docs: list[str], k1: float = 1.5, b: float = 0.75):
        self.k1, self.b = k1, b
        self.tfs = [Counter(tokens(d)) for d in docs]
        self.lens = [sum(tf.values()) for tf in self.tfs]
        self.avg = sum(self.lens) / max(len(self.lens), 1)
        df = Counter(t for tf in self.tfs for t in tf)
        n = len(docs)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}

    def score(self, query: str, idx: int) -> float:
        tf, dl = self.tfs[idx], self.lens[idx]
        s = 0.0
        for t in tokens(query):
            if t in tf:
                f = tf[t]
                s += self.idf[t] * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * dl / self.avg))
        return s
