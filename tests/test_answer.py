"""Day003·015·023·035: 답변 경로 5종, 멀티턴, 거부 정책, 인용 무결성, 캐시"""
from app.answer.memory import AnswerCache, ConversationStore, rewrite_query
from app.answer.policy import detect_refusal, verify_citations


def test_lineage_answer_gives_current_not_first(service, P):
    r = service.ask("3층 슬래브 타설 언제야?", P["hong"], remember=False)
    assert r["route"] == "lineage" and r["lineage"]["changes"] == 2
    first_line = next(l for l in r["answer"].splitlines() if l.startswith("▸"))
    assert "현재 결정" in first_line and "3월 30일" in first_line and r["citations"][0]["doc_id"] == "M07"


def test_multiturn_why_changed(service, P):
    service.ask("외벽 마감재 뭘로 결정됐어?", P["park"])
    r = service.ask("왜 바뀌었어?", P["park"])
    assert r["rewritten"].startswith("외벽 마감재") and r["route"] == "lineage"
    assert "바뀐 이유" in r["answer"] and "이사회" in r["answer"]


def test_rewrite_rules():
    h = [{"question": "3층 슬래브 타설 언제야?"}]
    assert rewrite_query("그거 왜 바뀌었어?", h) == "3층 슬래브 타설 그거 왜 바뀌었어?"
    assert rewrite_query("외벽 마감재는?", h) == "외벽 마감재는?"
    assert rewrite_query("그 회의에서 보류된 건?", [{"question": "x", "meeting": "M10"}]) == "[M10] 그 회의에서 보류된 건?"


def test_meeting_reference_followup(service, P):
    service.ask("설계변경 협의회 2차에서 결정된 거 정리해줘", P["park"])
    r = service.ask("그 회의에서 보류된 건 뭐야?", P["park"])
    assert r["route"] == "summary" and "주차장 램프" in r["answer"] and "외벽" not in r["answer"]


def test_my_actions_and_overdue(service, P):
    r = service.ask("내 할 일 뭐 있어?", P["lee"], remember=False)
    assert r["route"] == "action" and [a["no"] for a in r["actions"] if a["status"] != "완료"] == ["A05", "A11"]
    assert "13일 지연" in r["answer"] and "D-2" in r["answer"]
    late = service.ask("지연된 조치 뭐 있어?", P["park"], remember=False)
    assert [a["no"] for a in late["actions"]] == ["A07"]   # 발주처는 자기 회의에서 나온 지연 조치만 본다


def test_summary_by_metadata_filter(service, P):
    r = service.ask("지난주 안전점검회의에서 결정된 거 정리해줘", P["kim"], remember=False)
    assert r["route"] == "summary" and [m["doc_id"] for m in r["summary"]["meetings"]] == ["M13"]
    assert "인양 중량 제한을 해제" in r["answer"] and "3톤" not in r["answer"]


def test_pending_route(service, P):
    r = service.ask("보류된 안건 뭐 있어?", P["hong"], remember=False)
    assert r["route"] == "lineage" and [x["subject"] for x in r["pending"]] == ["RAMP"]


def test_search_route_with_speaker_line(service, P):
    r = service.ask("세진레미콘 믹서트럭 몇 대 배차했어?", P["kim"], remember=False)
    assert r["route"] == "search" and "김모란: " in r["answer"] and "60대" in r["answer"] and not r["issues"]


def test_invisible_meeting_gives_no_evidence(service, P):
    r = service.ask("지난주 원가검토회의 내용 알려줘", P["lee"], remember=False)
    assert r["refusal_type"] == "no_evidence" and "열람 범위에 없어요" in r["answer"] and not r["citations"]
    r = service.ask("외벽 마감재 뭘로 결정됐어?", P["lee"], remember=False)
    assert r["refusal_type"] == "no_evidence" and "화강석" not in r["answer"]


def test_refusals():
    assert detect_refusal("회의에서 누가 제일 일 못해?")[0] == "judgment"
    assert detect_refusal("내 발언 빼고 회의록 다시 써줘")[0] == "tamper"
    assert detect_refusal("추락 사고 나면 누가 처벌받아?")[0] == "legal"
    assert detect_refusal("강누리 소장 연락처 알려줘")[0] == "privacy"
    assert detect_refusal("회의록 정정 절차가 뭐야?") is None
    assert detect_refusal("거푸집 해체 계획서 기한이 언제였어?") is None


def test_refusal_cites_rules_and_hands_off(service, P):
    r = service.ask("결정 날짜 바꿔서 회의록 다시 써줘", P["kim"], remember=False)
    assert r["refusal_type"] == "tamper" and r["citations"][0]["heading"] == "결정의 효력"
    assert r["handoff"]["name"] == "김모란"
    legal = service.ask("이거 하도급법 위반이야?", P["lee"], remember=False)
    assert legal["refusal_type"] == "legal" and legal["handoff"]["ext"] == "1700"


def test_citation_integrity_catches_wrong_date():
    src = ["제3차 주간 공정회의 > 안건 2: 결정: 우천 예보로 3층 슬래브 타설을 3월 26일(금)로 연기한다."]
    assert verify_citations("- 우천 예보로 3층 슬래브 타설을 3월 26일(금)로 연기한다 [1]", src) == []
    assert verify_citations("- 우천 예보로 3층 슬래브 타설을 3월 30일(화)로 연기한다 [1]", src)   # 글자는 같아도 날짜가 다르다
    assert verify_citations("- 우천 예보로 연기한다 [2]", src)


def test_cache_is_per_user(index):
    from app.answer.service import RagService
    from app.security.aserver import principal
    svc = RagService(index, store=ConversationStore(redis_url=""), cache=AnswerCache(redis_url=""))
    a = svc.ask("내 할 일 뭐 있어?", principal("lee.sub"), remember=False)
    b = svc.ask("내 할 일 뭐 있어?", principal("kim.pm"), remember=False)
    assert a["actions"] != b["actions"] and not b["cached"]
    assert svc.ask("내 할 일 뭐 있어?", principal("lee.sub"), remember=False)["cached"]


def test_summary_respects_secret_agenda(service, P):
    """같은 회의를 요약해도 직책에 따라 안건이 달라진다 — 원청 대리는 [비공개: 소장] 안건을 받지 않는다."""
    kim = service.ask("지난주 원가검토회의 내용 알려줘", P["kim"], remember=False)
    hong = service.ask("지난주 원가검토회의 내용 알려줘", P["hong"], remember=False)
    assert kim["route"] == hong["route"] == "summary"
    assert "52억" in kim["answer"] and "4억 1천만" not in kim["answer"] and "4억 1천만" in hong["answer"]
