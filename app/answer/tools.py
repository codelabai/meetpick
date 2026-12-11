"""도구: 조치 사항 계산 · 회의 요약 재료 · 문의처 찾기. (Day003 tool use)

LLM 이 날짜를 세거나 표를 훑게 하지 않는다. 기한까지 며칠 남았는지, 무엇이 지연됐는지는 도구가 대장 행으로 계산하고
답변 줄에는 그 계산의 근거가 된 대장 행 번호를 단다.
"""
from __future__ import annotations

import datetime as dt

from ..config import settings
from ..domain import Principal
from ..ingest.index import KnowledgeIndex

OWNER_KEYS = {
    "회의록·조치 사항": ["회의록", "조치", "기록", "정정"],
    "공정·현장 총괄": ["공정", "일정", "타설", "크레인", "골조", "공사비", "증액", "기성"],
    "안전·보건": ["안전", "추락", "비계", "우천", "사고", "방호망", "야간", "소음"],
    "협력업체·작업 구역": ["협력업체", "작업 구역", "출입", "인원"],
    "법률·계약·중대재해": ["법률", "법적", "계약", "중대재해", "처벌", "소송", "위반", "하도급", "불법"],
    "설계변경": ["설계", "외벽", "마감재", "하중", "램프", "주차장", "패널", "VE"],
}


def find_owner(index: KnowledgeIndex, p: Principal, text: str) -> dict | None:
    """회의 운영 규정의 문의처 표에서 질문과 가장 맞는 담당을 고른다. 없으면 회의록 담당(공무팀)."""
    rows = {c.text.split(" / ")[0].removeprefix("업무: "): c for c in index.chunks
            if c.doc_id == "RULES" and c.kind == "table_row" and c.visible_to(p)}
    if not rows:
        return None
    best = max(OWNER_KEYS, key=lambda k: sum(w in text for w in OWNER_KEYS[k]))
    if not any(w in text for w in OWNER_KEYS[best]):
        best = "회의록·조치 사항"
    c = rows.get(best)
    if c is None:
        return None
    cells = dict(x.split(": ", 1) for x in c.text.split(" / ") if ": " in x)
    return {"task": cells.get("업무", best), "name": cells.get("담당", ""), "dept": cells.get("소속", ""),
            "ext": cells.get("내선", ""), "chunk_id": c.chunk_id}


def actions(index: KnowledgeIndex, p: Principal, owner: str | None = None, overdue: bool = False, soon: bool = False,
            meetings: set[str] | None = None, today: dt.date | None = None) -> list[dict]:
    """보이는 조치 사항(대장 행). owner·지연·임박(7일 이내)·회의 조건으로 거른다. 기한 순."""
    today = today or settings.today
    out = []
    for a in index.actions:
        if not a.access.ok(p):
            continue
        d = a.to_dict(today)
        if owner and a.owner != owner:
            continue
        if overdue and not d["overdue"]:
            continue
        if soon and not (a.status != "완료" and 0 <= d["days_left"] <= 7):
            continue
        if meetings is not None and a.meeting_id not in meetings:
            continue
        out.append(d)
    return sorted(out, key=lambda d: (d["status"] == "완료", d["due"]))


def due_text(d: dict) -> str:
    if d["status"] == "완료":
        return f"완료({d['done']})" if d["done"] else "완료"
    left = d["days_left"]
    return f"{-left}일 지연" if left < 0 else ("오늘 마감" if left == 0 else f"D-{left}")
