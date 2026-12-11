"""청킹 전략 6종. (Day028 fixed · recursive · semantic · parent-child  +  회의록 전용 2종)

meetpick 의 핵심 실험이다. 회의 기록은 일반 문서와 모양이 달라서, 어떻게 자르느냐가 답의 품질을 거의 결정한다.
  - 자막은 발언 하나가 짧다(1~2문장). 발언 하나씩 자르면 '결정'과 '그 이유'가 서로 다른 청크로 흩어진다.
  - 회의록은 안건 단위로 쓰여 있다. 글자 수로 자르면 안건 2의 결정과 안건 3의 보류가 한 청크에 섞인다.
  - 청크만 떼어 보면 '언제·어느 회의'인지 모른다. '지난주 공정회의 결정'을 찾으려면 청크가 날짜를 알아야 한다.

  fixed        글자 수(200)로 자른다 — 대조군
  recursive    문장을 모아 200자를 넘기 직전에 끊는다
  semantic     이웃 문장의 임베딩 유사도가 떨어지는 곳에서 끊는다
  parent_child 검색은 작은 child(90자), 답변에는 parent(400자)
  turn         발언(자막 큐) 하나 = 청크 하나 — 자막의 자연 단위
  agenda       안건 단위 + 자막은 '안건이 바뀌는 곳'에서 발언을 묶는다 + 청크 머리말에 회의 메타데이터를 붙인다 (운영 기본값)

agenda 의 머리말(contextual header): "[2027-04-12 제6차 주간 공정회의 · 안건 2]" 를 임베딩·BM25 입력 앞에 붙인다.
화면에 보이는 청크 본문에는 붙이지 않는다(검색용 텍스트와 표시용 텍스트를 나눈다).
"""
from __future__ import annotations

import re
from typing import Callable

SENT_RE = re.compile(r"(?<=[.!?])\s+|\n+")


def split_sentences(text: str) -> list[str]:
    return [s.strip() for s in SENT_RE.split(text) if s and s.strip()]


def fixed(text: str, size: int = 200, overlap: int = 30) -> list[str]:
    if overlap >= size:
        raise ValueError("overlap 은 size 보다 작아야 합니다")
    flat = " ".join(text.split())
    step = size - overlap
    return [flat[i:i + size] for i in range(0, max(len(flat) - overlap, 1), step)]


def recursive(text: str, max_chars: int = 200) -> list[str]:
    chunks, cur = [], ""
    for s in split_sentences(text):
        pieces = [s] if len(s) <= max_chars else [s[i:i + max_chars] for i in range(0, len(s), max_chars)]
        for piece in pieces:
            if cur and len(cur) + len(piece) + 1 > max_chars:
                chunks.append(cur)
                cur = piece
            else:
                cur = f"{cur} {piece}".strip()
    if cur:
        chunks.append(cur)
    return chunks


def semantic(text: str, embed: Callable[[str], list[float]], threshold: float = 0.12) -> list[str]:
    sents = split_sentences(text)
    if not sents:
        return []
    groups = [[sents[0]]]
    for prev, cur in zip(sents, sents[1:]):
        sim = sum(a * b for a, b in zip(embed(prev), embed(cur)))
        (groups.append([cur]) if sim < threshold else groups[-1].append(cur))
    return [" ".join(g) for g in groups]


def parent_child(text: str, parent_chars: int = 400, child_chars: int = 90) -> list[tuple[str, list[str]]]:
    return [(p, recursive(p, child_chars)) for p in recursive(text, parent_chars)]


def group_turns(turns: list[dict], subject_of: Callable[[str], list[str]], max_turns: int = 5,
                max_chars: int = 420) -> list[list[dict]]:
    """자막 발언을 '안건 덩어리'로 묶는다(agenda 전략의 자막 처리).

    새 덩어리를 시작하는 곳: 발언에 새 안건(결정 안건 사전)이 나오고 그 안건이 지금 덩어리에 없을 때,
    또는 비공개 구역의 경계(공개 발언과 비공개 발언은 절대 한 청크에 섞지 않는다), 또는 길이 한도.
    안건 언급이 없는 짧은 대답('네, 기한 안에 드리겠습니다')은 앞 발언에 붙는다 — 결정과 대답이 함께 남는다.
    """
    groups: list[list[dict]] = []
    cur_subjects: set[str] = set()
    for t in turns:
        subs = set(subject_of(t["text"]))
        size = sum(len(x["text"]) for x in groups[-1]) if groups else 0
        new = (not groups or t.get("restrict") != groups[-1][-1].get("restrict") or len(groups[-1]) >= max_turns
               or size + len(t["text"]) > max_chars or (subs and not subs & cur_subjects and cur_subjects))
        if new:
            groups.append([t])
            cur_subjects = set(subs)
        else:
            groups[-1].append(t)
            cur_subjects |= subs
    return groups


def header(meta: dict) -> str:
    """청크 머리말(contextual header): 날짜 · 회의 · 안건/화자. 검색 입력에만 붙는다."""
    parts = [meta.get("date", ""), meta.get("meeting", "")]
    if meta.get("agenda"):
        parts.append(meta["agenda"])
    if meta.get("speakers"):
        parts.append("발언 " + ",".join(meta["speakers"]))
    return "[" + " · ".join(p for p in parts if p) + "]"
