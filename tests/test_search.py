"""Day029·031·032·033·034: 참석 관계 기반 권한, 자기질의 메타데이터 필터, 하이브리드 검색, 결정 이력"""
import datetime as dt

from app.domain import find_subjects, parse_filter
from app.search.retriever import search

TODAY = dt.date(2027, 4, 20)


def test_visibility_follows_attendance(index, P):
    vis = {k: {d.doc_id for d in index.visible_docs(p)} for k, p in P.items()}
    assert len(vis["hong"]) == len(vis["kim"]) == 20                          # 원청은 현장 회의록 원장을 본다
    assert {"M03", "M04", "M10", "M11", "E02", "M14"}.isdisjoint(vis["lee"])  # 협력업체는 참석·공유 회의만
    assert vis["park"] == {"M03", "M10", "M11", "E02", "RULES", "GLOSSARY", "ACTIONS"}
    secret = [c for c in index.chunks if c.access.restrict == "소장"]
    assert secret and not any(c.visible_to(P["kim"]) for c in secret) and all(c.visible_to(P["hong"]) for c in secret)


def test_action_rows_inherit_meeting_scope(index, P):
    seen = lambda p: {a.no for a in index.actions if a.access.ok(p)}  # noqa: E731
    assert seen(P["park"]) == {"A02", "A07"}            # 설계변경 협의에서 나온 조치만
    assert "A09" in seen(P["hong"]) and "A09" not in seen(P["kim"])   # 증액 공문은 현장소장 이상


def test_parse_filter_dates_types_ordinal_speaker(index):
    f = parse_filter("지난주 안전점검회의에서 결정된 거", index.people, TODAY)
    assert (f.date_from, f.date_to, f.meeting_types, f.item_type) == (dt.date(2027, 4, 12), dt.date(2027, 4, 18),
                                                                       ("안전점검회의",), "결정")
    f = parse_filter("3주 전 공정회의", index.people, TODAY)
    assert (f.date_from, f.date_to) == (dt.date(2027, 3, 29), dt.date(2027, 4, 4))
    assert parse_filter("두 번째 설계변경 협의", index.people, TODAY).ordinal == 2
    assert parse_filter("홍기흥 소장이 말한 일정", index.people, TODAY).speakers == ("홍기흥",)
    assert parse_filter("4월 6일 회의", index.people, TODAY).date_from == dt.date(2027, 4, 6)
    assert parse_filter("가장 최근 공정회의", index.people, TODAY).latest


def test_filter_scopes_search(index, P):
    f = parse_filter("지난주 공정회의에서 4층 슬래브 얘기", index.people, TODAY)
    r = search(index, "4층 슬래브 타설", P["hong"], meta_filter=f)
    assert r["hits"] and {h.chunk.doc_id for h in r["candidates"]} == {"M12"}
    none = search(index, "원가", P["lee"], meta_filter=parse_filter("지난주 원가검토회의", index.people, TODAY))
    assert none["scoped"] == 0 and none["hits"] == []   # 보이지 않는 회의는 조건으로도 찾을 수 없다


def test_hybrid_finds_spoken_detail(index, P):
    r = search(index, "세진레미콘 믹서트럭 몇 대", P["kim"])
    assert r["hits"][0].chunk.doc_id == "M07" and "60대" in r["hits"][0].chunk.text


def test_subjects_prefer_longer_alias():
    assert find_subjects("타워크레인 사용 시간 나눈다") == ["CRANE_TIME"]
    assert find_subjects("타워크레인 해체 업체") == ["CRANE"]
    assert find_subjects("외부 비계 해체, 비계 하부 출입 통제")[0] == "SCAFFOLD"


def test_lineage_slab3(index, P):
    lin = index.lineage("SLAB3", P["lee"])
    assert [r["doc_id"] for r in lin] == ["M01", "M05", "E01", "M07"]
    assert [r["status"] for r in lin] == ["대체됨", "대체됨", "확정으로 이어짐", "유효"]
    assert "3월 30일" in lin[-1]["sentence"]


def test_lineage_respects_visibility(index, P):
    assert [r["doc_id"] for r in index.lineage("FACADE", P["park"])] == ["M03", "M10", "E02"]
    assert index.lineage("FACADE", P["lee"]) == []
    assert index.lineage("INCREASE", P["kim"]) == [] and len(index.lineage("INCREASE", P["hong"])) == 2


def test_pending_and_periodic(index, P):
    assert [r["subject"] for r in index.pending(P["hong"])] == ["RAMP"]
    assert [r["status"] for r in index.lineage("BILL", P["hong"])] == ["유효", "유효"]   # 3월 기성 ≠ 4월 기성
    assert [r["status"] for r in index.lineage("CRANE", P["hong"])] == ["보류→결정", "유효"]
