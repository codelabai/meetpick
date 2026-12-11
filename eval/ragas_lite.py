"""Ragas 핵심 지표 4종을 원리 수준으로 직접 계산한다. (Day040 Ragas — 커리큘럼 ragas_lite 와 같은 정의)

실제 Ragas 라이브러리는 LLM 으로 주장(claim)을 분해·판정하고 임베딩으로 관련도를 재므로
키가 없으면 돌릴 수 없다. 여기서는 같은 '정의'를 규칙 기반으로 계산한다.
키가 있는 환경에서는 같은 골든셋을 실제 Ragas 에 넣어 이 값과 비교할 수 있다.

- faithfulness: 답변의 주장 중 컨텍스트로 뒷받침되는 비율(환각 측정)
- answer_relevancy: 답변이 질문에 얼마나 관련 있는가
- context_precision: 검색된 컨텍스트 중 관련 있는 것이 '위쪽'에 있는가(순위 가중 정밀도)
- context_recall: 모범 답의 주장 중 검색 컨텍스트로 뒷받침되는 비율(검색 누락 측정)
"""
from __future__ import annotations

import re


def terms(text: str) -> set[str]:
    # 한글은 앞 2글자(조사·어미 제거 근사), 영문·숫자는 따로 뗀다('VPN은' → 'vpn' + '은' 이 붙지 않게)
    return {t[:2] if re.match(r"[가-힣]", t) else t for t in re.findall(r"[가-힣]{2,}|[a-z0-9]{2,}", text.lower())}


# 질문의 의문사·요청 표현. 답이 질문에 '답하고 있는지'와 무관한 말이라 관련도 계산에서 뺀다
# (실제 Ragas 는 답변에서 질문을 역생성해 임베딩으로 비교하므로 이런 기능어가 점수를 좌우하지 않는다)
Q_STOP = {"언제", "어떻", "알려", "뭐야", "얼마", "며칠", "무엇", "어디", "누구", "있어", "해야", "하나", "인가", "이야",
          "있나", "해줘", "되나", "시까", "몇시", "하면", "받아", "써야", "어떤", "할수", "있을", "받으", "뭐부", "먼저",
          "몇대", "몇명", "몇곳", "번째", "뭘로", "했어", "됐어", "정리", "말한", "지난", "회의", "결정", "정했", "배치", "조치", "누가", "있었"}


def claims(text: str) -> list[str]:
    return [c.strip() for c in re.split(r"(?<=[.!?])\s+|\n+|,\s*|그리고\s+", text) if len(c.strip()) > 3]


def supported(claim: str, contexts: list[str], ratio: float = 0.6) -> bool:
    ct = terms(claim)
    return any(len(ct & terms(c)) / max(len(ct), 1) >= ratio for c in contexts)


CITE_MARK = re.compile(r"\[\d+\]")
META = re.compile(r"기준일 \d{4}|확인한 내용입니다|찾았어요|모았어요|결정이에요|바뀌었어요|보류 중이에요|건이에요|회의 기록을 근거로|공식 효력은|말씀드립니다|안내드립니다")


def factual_claims(answer: str) -> list[str]:
    """사실 주장만 고른다. 인용 표시·상용구·괄호만 있는 조각은 주장이 아니다.

    실제 Ragas 는 LLM 이 답변에서 사실 진술만 뽑아낸다. 상용구 인사·면책 문구는
    사실 주장이 아니므로 채점에서 빠지는데, 규칙 기반에서는 이 필터가 그 역할을 한다.
    """
    out = []
    # '▸' 줄은 도구 계산·그래프 조회 결과다. 문장 대조가 아니라 근거 경로(그래프 관계·계산식)로 검증되므로 뺀다.
    text = "\n".join(l for l in answer.splitlines() if not l.strip().startswith("▸"))
    for c in claims(CITE_MARK.sub("", text)):
        if META.search(c) or c.strip().startswith("(") or len(terms(c)) < 3:
            continue
        out.append(c)
    return out


def faithfulness(answer: str, contexts: list[str]) -> float:
    cs = factual_claims(answer)
    return round(sum(supported(c, contexts) for c in cs) / len(cs), 3) if cs else 0.0


def answer_relevancy(question: str, answer: str) -> float | None:
    # 커리큘럼 정의 그대로: 질문 단어 중 답변에도 나타나는 비율. 답변 전체를 본다(에코 프레임 포함).
    q, a = terms(question) - Q_STOP, terms(CITE_MARK.sub("", answer))
    if not q:   # '내 할 일 뭐 있어?'처럼 내용어가 없는 질문은 단어 겹침으로 잴 수 없다 — 평균에서 뺀다
        return None
    return round(len(q & a) / len(q), 3)


def context_precision(contexts: list[str], reference: str) -> float:
    """관련 문서가 위쪽에 있을수록 높다(Average Precision 형태)."""
    rel = [supported(reference, [c], ratio=0.3) for c in contexts]
    hits, total = 0, 0.0
    for k, r in enumerate(rel, 1):
        if r:
            hits += 1
            total += hits / k
    return round(total / hits, 3) if hits else 0.0


def context_recall(reference: str, contexts: list[str]) -> float:
    cs = claims(reference)
    return round(sum(supported(c, contexts) for c in cs) / len(cs), 3) if cs else 0.0


def evaluate(question: str, answer: str, contexts: list[str], reference: str) -> dict:
    return {"faithfulness": faithfulness(answer, contexts),
            "answer_relevancy": answer_relevancy(question, answer),
            "context_precision": context_precision(contexts, reference),
            "context_recall": context_recall(reference, contexts)}
