"""검색: 권한 필터 → 자기질의 메타데이터 필터 → BM25+벡터 → RRF → 리랭킹. (Day029 메타데이터, Day031 하이브리드, Day032 리랭킹, Day033~034 권한)

순서가 핵심이다.
1) 권한(참석 관계 + 안건 비공개)을 '가장 먼저' 적용한다. 순위를 매긴 뒤 거르면 점수·개수로 정보가 샌다.
2) 질문에서 뽑은 메타데이터 조건(기간·회의 종류·차수·발언자·결정/보류/조치)으로 후보를 줄인다.
   '지난주 안전점검회의에서 정한 것'은 의미 검색만으로는 날짜를 지키지 못한다 — 6주치 회의가 모두 비슷한 말을 한다.
3) BM25(고유명사·숫자) · 벡터(비슷한 표현) 순위를 RRF 로 합치고, 상위 후보만 리랭커로 다시 정렬한다.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

from ..domain import MetaFilter, Principal, find_subjects
from ..ingest.index import Chunk, KnowledgeIndex
from . import pgstore
from .embedding import cosine
from .textutil import bigrams, words

RRF_K = 60


@dataclass
class Hit:
    chunk: Chunk
    bm25_rank: int | None
    vector_rank: int | None
    rrf: float
    rerank: float = 0.0

    def to_dict(self) -> dict:
        c = self.chunk
        return {"chunk_id": c.chunk_id, "doc_id": c.doc_id, "title": c.title, "heading": c.heading, "text": c.text,
                "kind": c.kind, "meta": {k: v for k, v in c.meta.items() if k not in ("cells", "attendees", "parent")},
                "items": c.items, "restricted": c.restricted, "policy": c.policy_label, "bm25_rank": self.bm25_rank,
                "vector_rank": self.vector_rank, "rrf": round(self.rrf, 4), "rerank": round(self.rerank, 3)}


def apply_filter(index: KnowledgeIndex, ids: list[int], f: MetaFilter | None) -> list[int]:
    """메타데이터 조건에 맞는 청크만. 조건이 없으면 그대로."""
    if f is None or (f.empty() and not f.item_type):
        return ids
    chunks = index.chunks
    out = ids
    if not f.empty():
        out = [i for i in out if chunks[i].meta.get("meeting_id") in index.docs and chunks[i].kind != "table_row"
               and f.match_meeting(chunks[i].meta)]
        if f.ordinal:
            out = [i for i in out if chunks[i].meta.get("ordinal") == f.ordinal]
        if f.latest and out:
            last = max((chunks[i].meta["date"], chunks[i].meta.get("time", "")) for i in out)
            out = [i for i in out if (chunks[i].meta["date"], chunks[i].meta.get("time", "")) == last]
        if f.speakers:
            out = [i for i in out if set(f.speakers) & set(chunks[i].meta.get("speakers") or [])]
    if f.item_type and not f.empty():   # 구분 조건은 회의 조건과 함께일 때만('어떻게 조치했어?'의 '조치'는 필터가 아니다)
        typed = [i for i in out if f.item_type in chunks[i].items]
        out = typed or out   # 구분이 하나도 안 붙은 기록이면 구분 조건만은 풀어 준다(기간·회의 조건은 유지)
    return out


def rerank_score(query: str, chunk: Chunk, vec_sim: float) -> float:
    """가벼운 교차 점수 리랭커. 실제 서비스에서는 BGE-Reranker 같은 cross-encoder 로 바꾼다.

    = 0.55 x 질문 핵심어 포함 비율 + 0.20 x 벡터 유사도 + 0.25 x 결정 안건 일치
    안건 일치: 질문의 안건(외벽 마감재·3층 슬래브 …)이 청크와 같으면 1, 다른 안건이면 0, 안건이 없으면 0.5
    """
    body = f"{chunk.heading} {chunk.text}"
    q_words = [w for w in words(query) if len(w) >= 2]
    q_grams, b_grams = set(bigrams(query)), set(bigrams(body))
    word_hit = sum(1 for w in q_words if w in body.lower()) / max(len(q_words), 1)
    gram_hit = len(q_grams & b_grams) / max(len(q_grams), 1)
    coverage = 0.5 * word_hit + 0.5 * gram_hit
    q_sub, c_sub = set(find_subjects(query)), set(chunk.subjects)
    subject = 0.5 if not q_sub or not c_sub else (1.0 if q_sub & c_sub else 0.0)
    return 0.55 * coverage + 0.20 * max(vec_sim, 0.0) + 0.25 * subject


def search(index: KnowledgeIndex, query: str, p: Principal, k: int = 4, candidates: int = 10,
           meta_filter: MetaFilter | None = None, use_rerank: bool = True) -> dict:
    allowed = [i for i, c in enumerate(index.chunks) if c.visible_to(p)]
    scoped = apply_filter(index, allowed, meta_filter)
    base = {"allowed": len(allowed), "scoped": len(scoped)}
    if not scoped:
        return {"hits": [], "candidates": [], "before_rerank": [], **base}
    qv = index.embedder.embed(query)
    bm = sorted(((index.bm25.score(query, i), i) for i in scoped), reverse=True)
    # 벡터 다리: pgvector 가 붙어 있으면 유사도를 SQL(cosine 거리)로 계산하고, 없거나 쿼리가 실패하면 파이썬으로 계산한다
    sims = pgstore.vector_scores(index.pg, qv, [index.chunks[i].chunk_id for i in scoped]) if index.pg is not None else None
    if sims is not None:
        vs = sorted(((sims.get(index.chunks[i].chunk_id, 0.0), i) for i in scoped), reverse=True)
    else:
        vs = sorted(((cosine(qv, index.chunks[i].vector), i) for i in scoped), reverse=True)
    bm_rank = {i: r for r, (s, i) in enumerate(bm[:candidates], 1) if s > 0}
    vec_rank = {i: r for r, (_, i) in enumerate(vs[:candidates], 1)}
    vec_sim = {i: s for s, i in vs}
    fused: dict[int, float] = {}
    for ranks in (bm_rank, vec_rank):
        for i, r in ranks.items():
            fused[i] = fused.get(i, 0.0) + 1.0 / (RRF_K + r)
    pool = sorted(fused, key=fused.get, reverse=True)[:candidates]
    hits = [Hit(index.chunks[i], bm_rank.get(i), vec_rank.get(i), fused[i]) for i in pool]
    before = [h.chunk.chunk_id for h in hits]
    dates = sorted({h.chunk.meta.get("date", "") for h in hits if h.chunk.meta.get("date")})
    for h, i in zip(hits, pool):
        h.rerank = rerank_score(query, h.chunk, vec_sim[i])
        # 같은 점수면 나중 기록을 앞에: 회의 기록은 뒤의 기록이 앞의 결정을 갱신한다(최대 +0.02, 순위를 뒤집지 않는 동점 처리)
        if len(dates) > 1 and h.chunk.meta.get("date") in dates:
            h.rerank += 0.02 * dates.index(h.chunk.meta["date"]) / (len(dates) - 1)
    if use_rerank:
        hits.sort(key=lambda h: h.rerank, reverse=True)
    return {"hits": hits[:k], "candidates": hits, "before_rerank": before, **base}


def meetings_in(index: KnowledgeIndex, p: Principal, f: MetaFilter) -> list:
    """메타데이터 조건에 맞는 '회의' 목록(요약 경로용). 메일·대장·규정 제외, 날짜순."""
    ms = [d for d in index.meetings(p) if d.meeting_type != "메일"]
    meta = lambda d: {"date": d.date, "meeting_type": d.meeting_type}  # noqa: E731
    ms = [d for d in ms if f.match_meeting(meta(d))]
    if f.ordinal:
        ms = [d for d in ms if d.ordinal == f.ordinal]
    if f.latest and ms:
        ms = [ms[-1]]
    return ms


def today_of(index: KnowledgeIndex) -> dt.date:
    return dt.date.fromisoformat(index.anchor) if index.anchor else dt.date.today()
