"""Day024·026·028·029: 형식 8종 파서(VTT·SRT·EML 신규), 회의 메타데이터, 음성 숫자 마스킹, 청킹 6종, 상대 날짜 데이터"""
import datetime as dt
import importlib.util
from pathlib import Path
from zipfile import ZipFile

import pytest

from app.config import ROOT
from app.ingest import chunking
from app.ingest.index import STRATEGIES, KnowledgeIndex, classify
from app.ingest.masking import mask_pii
from app.ingest.parsers import parse_file, strip_quoted

RAW = ROOT / "data" / "raw"


def test_vtt_note_metadata_voice_and_secret_block():
    p = parse_file(RAW / "transcripts" / "M10_설계변경협의_2차.vtt")
    assert p.file_meta["회의"] == "설계변경 협의회 2차" and p.file_meta["일시"].startswith("2027-04-06")
    first = p.elements[0]
    assert first.kind == "turn" and first.heading == "박미금" and first.meta["start"] == "00:00:04"
    # NOTE 비공개 시작/끝 사이의 발언만 원청 비공개
    assert [e.restrict for e in p.elements][-3:] == [None, "원청", "원청"]


def test_srt_and_docx_and_pptx():
    srt = parse_file(RAW / "transcripts" / "M06_안전점검_1차.srt").elements
    assert srt[0].heading == "최강남" and srt[0].meta["format"] == "SRT"
    docx = parse_file(RAW / "minutes" / "M04_원가검토_1차.docx")
    assert docx.file_meta["작성"] == "김모란" and "참석" in docx.file_meta
    assert [(e.meta["agenda_no"], e.restrict) for e in docx.elements] == [(1, "원청"), (2, "원청"), (3, "소장"), (4, "소장")]
    assert "[비공개" not in docx.elements[2].heading   # 표시는 제목에서 떼고 권한으로만 남긴다
    pptx = parse_file(RAW / "reports" / "M11_발주처_월간보고.pptx").elements
    assert pptx[2].heading == "주요 결정 사항" and "R&D" in pptx[0].text


def test_eml_headers_and_quote_removal():
    p = parse_file(RAW / "mail" / "E01_re_이오리_회신.eml")
    assert p.file_meta["from"] == "이오리" and p.file_meta["in_reply_to"] and p.file_meta["quoted_lines_removed"] == 6
    body = p.elements[0].text
    assert "24명" in body and "배치플랜트" not in body   # 인용된 원문은 회신 메일에서 다시 색인되지 않는다
    text, n = strip_quoted("확인했습니다.\n\n-----Original Message-----\nFrom: x\n> 원문")
    assert text == "확인했습니다." and n == 3


def test_masking_digits_spoken_and_josa():
    out, c = mask_pii("급하시면 제 휴대폰 공일공 팔팔이사에 육육오공으로 연락 주세요")
    assert "팔팔이사" not in out and c == {"휴대전화(음성)": 1}
    out, c = mask_pii("주민번호 850315-1234567은 지워 주세요. 메일 a.b@hangyeol.co.kr, 010-8824-6650로")
    assert c == {"주민등록번호": 1, "휴대전화": 1, "이메일": 1} and "1234567" not in out
    assert mask_pii("이사회 의견, 오이 한 개, 내선 301")[1] == {}   # 일반 낱말·내선은 건드리지 않는다


def test_index_has_no_raw_pii(index):
    import re
    raw = re.compile(r"(?<!\d)01[016789]-\d{3,4}-\d{4}(?!\d)|(?<!\d)\d{6}-[1-4]\d{6}(?!\d)|팔팔이사|@seumbio")
    assert not [c.chunk_id for c in index.chunks if raw.search(c.text)]
    assert index.docs["M02"].masked == {"휴대전화(음성)": 1} and index.docs["M06"].masked == {"주민등록번호": 1}


def test_classify_sentences():
    assert classify("결정: 22시 이후 야간 작업을 금지한다.", "DOCX") == "결정"
    assert classify("실험동 바닥 하중 상향은 구조 검토 결과를 보고 결정하도록 보류하겠습니다.", "VTT") == "보류"
    assert classify("거푸집 해체 계획서를 4월 7일까지 제출해 주세요.", "VTT") == "조치"
    assert classify("공정에는 영향이 없습니다.", "VTT") is None


def test_group_turns_never_mixes_secret_block():
    turns = [{"text": "외벽 마감재는 결정하겠습니다", "restrict": None}, {"text": "네", "restrict": None},
             {"text": "증액 협상 근거로 쓰죠", "restrict": "원청"}]
    groups = chunking.group_turns(turns, lambda t: ["FACADE"] if "외벽" in t else [])
    assert [len(g) for g in groups] == [2, 1]


def test_fixed_chunk_overlap():
    with pytest.raises(ValueError):
        chunking.fixed("abc", 10, 10)
    pieces = chunking.fixed("가" * 450, 200, 30)
    assert len(pieces) == 3 and all(len(p) <= 200 for p in pieces)


@pytest.mark.parametrize("strategy", STRATEGIES)
def test_every_strategy_keeps_permissions(strategy, P):
    """어떤 청킹 전략이든 비공개 구역이 공개 청크에 섞이면 안 된다(실험이 보안을 깨면 안 된다)."""
    ix = KnowledgeIndex(strategy=strategy).build()
    lee_text = " ".join(c.text for c in ix.chunks if c.visible_to(P["lee"]))
    assert "1억 3천만" not in lee_text and "증액" not in lee_text and "화강석" not in lee_text


def test_agenda_header_only_in_search_text(index):
    c = next(c for c in index.chunks if c.doc_id == "M07" and c.kind == "turns")
    assert c.search_text.startswith("[2027-03-29 · 제4차 주간 공정회의") and not c.text.startswith("[")


def test_data_dates_are_relative_to_anchor(tmp_path):
    spec = importlib.util.spec_from_file_location("make_data", ROOT / "data" / "make_data.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    out = mod.generate(dt.date(2027, 9, 8), tmp_path)   # 수요일 기준일
    ix = KnowledgeIndex(data_dir=out).build()
    last_week = [d for d in ix.docs.values() if d.meeting_type == "공정회의" and d.ordinal == 6][0]
    assert last_week.date == "2027-08-30"   # 기준 주 월요일(9/6) - 7일 = 지난주 월요일
    assert {d.doc_id for d in ix.docs.values()} == {d.doc_id for d in KnowledgeIndex().build().docs.values()}


def _assert_raw_matches(expected, generated):
    """압축 방식이 달라도 파일 목록과 문서 내부 내용은 같아야 한다."""
    def files(root):
        return {p.relative_to(root) for p in root.rglob("*") if p.is_file()}

    paths = files(expected)
    assert paths == files(generated)
    for path in sorted(paths):
        left, right = expected / path, generated / path
        if path.suffix.lower() not in {".docx", ".xlsx", ".pptx", ".hwpx"}:
            assert left.read_bytes() == right.read_bytes(), path
            continue
        with ZipFile(left) as a, ZipFile(right) as b:
            assert a.namelist() == b.namelist(), path
            for x, y in zip(a.infolist(), b.infolist(), strict=True):
                assert a.read(x) == b.read(y), (path, x.filename)


def test_committed_raw_matches_generator(tmp_path):
    """기준일로 재생성한 원본 데이터와 저장소의 내용을 대조한다."""
    spec = importlib.util.spec_from_file_location("make_data", ROOT / "data" / "make_data.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    out = mod.generate(dt.date(2027, 4, 20), tmp_path)
    _assert_raw_matches(RAW, out / "raw")
    assert (out / "manifest.json").read_bytes() == (ROOT / "data" / "manifest.json").read_bytes()
