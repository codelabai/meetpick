"""비교 실험 모음. 같은 골든셋으로 설계 선택지를 숫자로 비교한다.

- Day028 청킹 6종(+머리말 유무) — meetpick 의 핵심 실험: hit@1 · recall@4 · 결정 완결성 · 옛 결정 1위 비율
- Day029 메타데이터 필터 유무: 기간·회의·발언자 조건 질문의 hit@1
- 결정 이력 경로 유무: 번복된 안건 질문에서 '옛 결정을 현재처럼 답한 비율'(번복 오답률)
- Day030 임베딩 3종 · Day032 리랭킹 전후 MRR · Day042 검색 방식 · 모델별 비용
"""
from __future__ import annotations

import copy

from app.answer.llm import PRICE_PER_1M, USD_KRW
from app.domain import parse_filter
from app.ingest.index import STRATEGIES, KnowledgeIndex
from app.search.embedding import HashEmbedder, cosine
from app.search.retriever import search
from app.security.aserver import principal


def answerable(golden: list[dict]) -> list[dict]:
    return [g for g in golden if not g.get("expect_refusal") and g.get("expect_docs") and g["expect_docs"] != ["ACTIONS"]]


def who(g: dict):
    return principal(g["user"])


def _filter(index, q: str):
    return parse_filter(q, index.people)


# ---------------------------------------------------------------- Day028 청킹 (핵심 실험)
STRATEGY_LABEL = {"agenda": "안건 단위 + 메타 머리말 (운영)", "agenda_nohdr": "안건 단위 (머리말 없음)",
                  "turn": "발언 1개 = 청크", "fixed": "고정 200자", "recursive": "문장 재귀 200자",
                  "semantic": "의미 경계", "parent_child": "parent-child"}


def chunking_compare(golden: list[dict], index: KnowledgeIndex) -> dict:
    """전략마다 색인을 새로 만들고, 운영과 같은 검색(권한 → 메타 필터 → 하이브리드 → 리랭킹)으로 잰다.

    hit@1      1위 청크(답변용 본문)에 정답 핵심어가 있는가
    recall@4   상위 4개 중 하나라도 정답 핵심어가 있는가
    complete@1 1위 청크 하나에 핵심어가 '모두' 있는가 — 결정과 날짜·담당·수치가 한 청크에 같이 있어야 한 번에 답한다
    stale@1    번복된 안건 질문에서 1위 청크가 옛 결정(대체된 날짜·내용)만 담고 있는가 — 낮을수록 좋다
    """
    qs = answerable(golden)
    stale_qs = [g for g in qs if g.get("stale")]
    variants = {name: KnowledgeIndex(strategy=name).build() for name in STRATEGIES if name != "agenda"}
    variants["agenda"] = index
    variants["agenda_nohdr"] = KnowledgeIndex(strategy="agenda", use_header=False).build()
    out = {}
    for name in ("agenda", "agenda_nohdr", "turn", "fixed", "recursive", "semantic", "parent_child"):
        ix = variants[name]
        h1 = r4 = c1 = st = 0
        for g in qs:
            hits = search(ix, g["question"], who(g), k=4, meta_filter=_filter(ix, g["question"]))["hits"]
            ctx = [h.chunk.context for h in hits]
            kw = g["keywords"]
            h1 += bool(ctx) and kw[0] in ctx[0]
            r4 += any(kw[0] in c for c in ctx)
            c1 += bool(ctx) and all(k in ctx[0] for k in kw)
            if g in stale_qs:
                st += bool(ctx) and any(s in ctx[0] for s in g["stale"]) and not any(k in ctx[0] for k in kw)
        n = len(qs)
        out[name] = {"label": STRATEGY_LABEL[name], "chunks": len(ix.chunks),
                     "avg_len": round(sum(len(c.context) for c in ix.chunks) / len(ix.chunks)),
                     "hit@1": round(h1 / n, 3), "recall@4": round(r4 / n, 3), "complete@1": round(c1 / n, 3),
                     "stale@1": round(st / max(len(stale_qs), 1), 3)}
    return out


# ---------------------------------------------------------------- Day029 메타데이터 필터 유무
def metafilter_compare(index, golden) -> dict:
    """기간·회의·발언자 조건 질문에서 (1) 필터 없이 머리말 없는 청크 (2) 필터 없이 머리말만 (3) 자기질의 필터.
    머리말은 필터가 실패했을 때(조건을 못 뽑았을 때)의 안전망이다 — 필터가 있으면 둘의 차이는 거의 없다."""
    qs = [g for g in answerable(golden) if g["category"] == "메타필터"]
    plain = KnowledgeIndex(strategy="agenda", use_header=False).build()
    out = {}
    for name, ix, use in (("필터 없음 · 머리말 없음", plain, False), ("필터 없음 · 메타 머리말", index, False),
                          ("자기질의 메타 필터", index, True)):
        h1 = r4 = 0
        for g in qs:
            f = _filter(ix, g["question"]) if use else None
            hits = search(ix, g["question"], who(g), k=4, meta_filter=f)["hits"]
            docs = [h.chunk.doc_id for h in hits]
            h1 += bool(docs) and docs[0] in g["expect_docs"]
            r4 += any(d in g["expect_docs"] for d in docs)
        out[name] = {"hit@1": round(h1 / len(qs), 3), "recall@4": round(r4 / len(qs), 3), "n": len(qs)}
    return out


# ---------------------------------------------------------------- 결정 이력 경로 유무 (번복 오답률)
def lineage_compare(svc, golden) -> dict:
    """번복된 안건 질문을 '검색 경로만'으로 답했을 때와 '결정 이력 경로'로 답했을 때,
    답의 첫 사실 줄이 옛 결정(stale)을 담거나 현재 결정을 놓친 비율."""
    qs = [g for g in golden if g.get("stale")]
    rows = []

    def first_fact(answer: str) -> str:
        return next((l for l in answer.splitlines() if l.startswith(("- ", "▸"))), "")

    for g in qs:
        p = who(g)
        full = svc.ask(g["question"], p, remember=False, use_cache=False)
        only = {"question": g["question"], "rewritten": None, "issues": [], "trace": {"steps": []}, "model": svc.llm.name,
                "citations": [], "refusal_type": None, "answer": ""}
        svc._search_route(only, g["question"], p, parse_filter(g["question"], svc.index.people))
        wrong = lambda a: any(s in first_fact(a) for s in g["stale"]) or not any(k in first_fact(a) for k in g["keywords"])  # noqa: E731
        rows.append({"question": g["question"], "search_only": first_fact(only["answer"])[:90],
                     "search_only_wrong": wrong(only["answer"]), "lineage": first_fact(full["answer"])[:90],
                     "lineage_wrong": wrong(full["answer"])})
    n = max(len(rows), 1)
    return {"rows": rows, "search_only_wrong_rate": round(sum(r["search_only_wrong"] for r in rows) / n, 3),
            "lineage_wrong_rate": round(sum(r["lineage_wrong"] for r in rows) / n, 3)}


# ---------------------------------------------------------------- Day042 검색 방식
def retrieval(index, golden) -> dict:
    out = {}
    qs = answerable(golden)
    for name in ("BM25 단독", "벡터 단독", "하이브리드(BM25+벡터)", "하이브리드+메타 필터+리랭킹"):
        top1 = rec4 = 0
        for g in qs:
            allowed = [i for i, c in enumerate(index.chunks) if c.visible_to(who(g))]
            if name == "BM25 단독":
                docs = [index.chunks[i].doc_id for i in sorted(allowed, key=lambda i: index.bm25.score(g["question"], i), reverse=True)[:4]]
            elif name == "벡터 단독":
                qv = index.embedder.embed(g["question"])
                docs = [index.chunks[i].doc_id for i in sorted(allowed, key=lambda i: cosine(qv, index.chunks[i].vector), reverse=True)[:4]]
            else:
                full = name.endswith("리랭킹")
                r = search(index, g["question"], who(g), k=4, use_rerank=full, meta_filter=_filter(index, g["question"]) if full else None)
                docs = [h.chunk.doc_id for h in r["hits"]]
            top1 += bool(docs) and docs[0] in g["expect_docs"]
            rec4 += any(d in g["expect_docs"] for d in docs)
        out[name] = {"top1": round(top1 / len(qs), 3), "recall@4": round(rec4 / len(qs), 3)}
    return out


# ---------------------------------------------------------------- Day030 임베딩
# 회의 기록과 '다른 표현'으로 물은 질문 — 골든셋은 기록 표현을 그대로 쓰는 경우가 많아 임베딩 차이가 드러나지 않는다
PARAPHRASE = [
    {"question": "콘크리트 붓는 날 비 와서 미뤘던 거", "expect_docs": ["M05"]},
    {"question": "건물 겉면 자재 바꾸는 얘기", "expect_docs": ["M03", "M10", "E02", "M11"]},
    {"question": "크레인으로 들 수 있는 무게", "expect_docs": ["M06", "M13"]},
    {"question": "밤에 공사하는 것 소음 때문에", "expect_docs": ["M05"]},
    {"question": "비 올 때 작업 멈추는 기준", "expect_docs": ["M06"]},
    {"question": "레미콘 공장 고장", "expect_docs": ["E01"]},
    {"question": "공사비 더 받기로 한 금액", "expect_docs": ["M14", "M04"]},
    {"question": "떨어짐 막는 그물 설치", "expect_docs": ["M02", "M06", "M11"]},
]


def embedding_compare(index, golden) -> dict:
    out = {}
    p = principal("hong.site")
    for mode in ("word", "bigram", "synonym"):
        emb = HashEmbedder(mode)
        vecs = [emb.embed(c.search_text) for c in index.chunks]
        r1 = r4 = 0
        for g in PARAPHRASE:
            qv = emb.embed(g["question"])
            allowed = [i for i, c in enumerate(index.chunks) if c.visible_to(p)]
            docs = [index.chunks[i].doc_id for i in sorted(allowed, key=lambda i: cosine(qv, vecs[i]), reverse=True)[:4]]
            r1 += docs[0] in g["expect_docs"]
            r4 += any(d in g["expect_docs"] for d in docs)
        out[emb.name] = {"recall@1": round(r1 / len(PARAPHRASE), 3), "recall@4": round(r4 / len(PARAPHRASE), 3)}
    return out


# ---------------------------------------------------------------- Day032 리랭킹
def rerank_compare(index, golden) -> dict:
    def mrr(use_rerank: bool) -> float:
        total, qs = 0.0, answerable(golden)
        for g in qs:
            r = search(index, g["question"], who(g), k=10, use_rerank=use_rerank)
            for rank, h in enumerate(r["candidates"], 1):
                if h.chunk.doc_id in g["expect_docs"]:
                    total += 1 / rank
                    break
        return round(total / len(qs), 3)
    return {"before": mrr(False), "after": mrr(True)}


# ---------------------------------------------------------------- Day042 비용
def cost_compare(svc, golden) -> dict:
    usages = []
    for g in answerable(golden):
        r = svc.ask(g["question"], who(g), remember=False, use_cache=False)
        if r.get("usage"):
            usages.append(r["usage"])
    tin = sum(u["input_tokens"] for u in usages) / max(len(usages), 1)
    tout = sum(u["output_tokens"] for u in usages) / max(len(usages), 1)
    out = {}
    for model, (pin, pout) in PRICE_PER_1M.items():
        per_q = (tin * pin + tout * pout) / 1e6 * USD_KRW
        out[model] = {"per_q": round(per_q, 3), "monthly": round(per_q * 3000), "monthly_cached": round(per_q * 3000 * 0.7)}
    out["_tokens"] = {"avg_input": round(tin), "avg_output": round(tout), "llm_answers": len(usages)}
    return out


def run_all(index, golden, svc) -> dict:
    cost = cost_compare(svc, golden)
    tokens = cost.pop("_tokens")
    return {"chunking": chunking_compare(golden, index), "metafilter": metafilter_compare(index, golden),
            "lineage": lineage_compare(svc, golden), "retrieval": retrieval(index, golden),
            "embedding": embedding_compare(copy.copy(index), golden), "rerank": rerank_compare(index, golden),
            "cost": cost, "tokens": tokens}
