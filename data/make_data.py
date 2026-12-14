"""교육용 가상 데이터 생성기 — 한결건설(주) '판교 세움바이오 R&D센터 신축공사' 현장 회의 기록.

실행: python data/make_data.py [--anchor 2027-04-20] → data/raw/ 아래 문서 19종(8개 형식)과 data/manifest.json

날짜는 기준일(anchor) 기준 상대 날짜다. 회의는 '기준일이 속한 주의 6주 전 ~ 지난주' 월~금에 열리고,
앞으로의 일정(4층 슬래브·타워크레인 해체·조치 기한)은 기준일 뒤 평일이다.
그래서 언제 열어도 '지난주 안전점검회의'·'3주 전 공정회의' 같은 질문이 실제 회의를 가리킨다.
테스트·평가는 기준일 2027-04-20 으로 만든 data/raw 를 쓰고(커밋됨), 화면은 오늘 기준으로 data/live/ 에 만든다.

형식: DOCX 회의록 6 · VTT 화상회의 자막 5 · SRT 현장 녹화 자막 2 · EML 메일 3 · PPTX 보고 1 · XLSX 조치 대장 1 · MD 규정 1 · CSV 용어집 1
메타데이터 출처가 형식마다 다르다(Day029): VTT 는 NOTE 블록, DOCX 는 머리 표, SRT 는 매니페스트(회의 시스템 DB), EML 은 메일 헤더.
권한: 회의 참석자와 참석자 소속 회사에 공유. 원청 내부 안건은 [비공개: 원청], 현장소장 이상은 [비공개: 소장].
모든 회사·인물·숫자·연락처는 가상이다.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import io
import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from openpyxl import Workbook

HERE = Path(__file__).resolve().parent
PINNED = dt.date(2027, 4, 20)
PROJECT = "판교 세움바이오 R&D센터 신축공사"
PRIME = "한결건설"
# 생성 로직(필드·문구·규칙)을 바꾸면 올린다 — 라이브의 data/live/ 캐시는 이 버전이 다르면 다시 만든다.
# 올리지 않으면 라이브는 git 미추적 캐시가 재배포 후에도 살아남아 옛 데이터를 계속 서빙한다.
DATA_VERSION = 2

# 사람 원장: 이름 → (소속, 직책). 회의 메타데이터의 참석자는 이 원장의 이름으로 적는다.
PEOPLE = {
    "홍기흥": ("한결건설", "현장소장"),
    "김모란": ("한결건설", "공무팀 대리"),
    "정다운": ("한결건설", "공사과장"),
    "최강남": ("한결건설", "안전관리자"),
    "이오리": ("다온골조", "현장대리인"),
    "강누리": ("누리전기", "현장소장"),
    "박미금": ("세움바이오", "시설팀 감독관"),
    "윤재희": ("한빛건축", "설계 PM"),
}
WEEKDAY = "월화수목금토일"


def kd(d: dt.date) -> str:
    return f"{d.month}월 {d.day}일({WEEKDAY[d.weekday()]})"


def attendee_line(names: list[str]) -> str:
    return ", ".join(f"{n}({PEOPLE[n][0]} {PEOPLE[n][1]})" for n in names)


FIXED_TIME = (2027, 1, 1, 0, 0, 0)


def write_zip(path: Path, files: dict[str, bytes | str]) -> None:
    """ZIP 항목 시각을 고정해 같은 기준일이면 바이트까지 같은 파일을 만든다(커밋 diff 가 생기지 않게)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(path, "w", ZIP_DEFLATED) as z:
        for name, data in files.items():
            info = ZipInfo(name, FIXED_TIME)
            info.compress_type = ZIP_DEFLATED
            z.writestr(info, data.encode("utf-8") if isinstance(data, str) else data)


def rezip(path: Path, raw: bytes) -> None:
    """openpyxl 이 저장 시각을 docProps/core.xml 에 넣으므로 시각을 고정값으로 바꿔 다시 묶는다."""
    import re
    src = ZipFile(io.BytesIO(raw))
    files = {n: src.read(n) for n in sorted(src.namelist())}
    if "docProps/core.xml" in files:
        files["docProps/core.xml"] = re.sub(rb"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", b"2027-01-01T00:00:00Z",
                                            files["docProps/core.xml"])
    write_zip(path, files)


class Gen:
    def __init__(self, anchor: dt.date, root: Path):
        self.anchor, self.root = anchor, root
        self.mon0 = anchor - dt.timedelta(days=anchor.weekday())
        self.docs: list[dict] = []

    # ------------------------------------------------------------ 날짜
    def wk(self, w: int, wd: int) -> dt.date:
        """기준 주 월요일 + w주 + wd일 (wd 0=월)."""
        return self.mon0 + dt.timedelta(days=7 * w + wd)

    def fut(self, n: int) -> dt.date:
        """기준일 + n일. 주말이면 다음 월요일로 민다(현장 일정은 평일)."""
        d = self.anchor + dt.timedelta(days=n)
        while d.weekday() >= 5:
            d += dt.timedelta(days=1)
        return d

    def out(self, rel: str) -> Path:
        p = self.root / "raw" / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        return p

    def add(self, doc_id: str, title: str, mtype: str, date: dt.date, path: str, attendees: list[str],
            time: str = "", place: str = "", shared: list[str] | None = None, ordinal: int | None = None, **extra) -> None:
        self.docs.append({"doc_id": doc_id, "title": title, "meeting_type": mtype, "date": date.isoformat(),
                          "time": time, "place": place, "path": path, "attendees": attendees,
                          "shared_with": shared or [], "ordinal": ordinal, **extra})

    # ------------------------------------------------------------ DOCX 회의록
    def docx(self, rel: str, title: str, header: list[tuple[str, str]], agendas: list[tuple[str, list[str]]]) -> None:
        W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"

        def esc(t: str) -> str:
            return t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

        def para(text: str, style: str | None = None) -> str:
            ppr = f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>' if style else ""
            return f'<w:p>{ppr}<w:r><w:t xml:space="preserve">{esc(text)}</w:t></w:r></w:p>'

        def table(rows: list[list[str]]) -> str:
            return "<w:tbl>" + "".join("<w:tr>" + "".join(f"<w:tc>{para(c)}</w:tc>" for c in r) + "</w:tr>" for r in rows) + "</w:tbl>"

        body = para(title, "Title") + table([["항목", "내용"], *[[k, v] for k, v in header]])
        for head, lines in agendas:
            body += para(head, "Heading1") + "".join(para(t) for t in lines)
        doc = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document xmlns:w="{W}"><w:body>{body}'
               '<w:sectPr/></w:body></w:document>')
        ct = ('<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
              '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
              '<Default Extension="xml" ContentType="application/xml"/>'
              '<Override PartName="/word/document.xml" '
              'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
        rels = ('<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
                'Target="word/document.xml"/></Relationships>')
        write_zip(self.out(rel), {"[Content_Types].xml": ct, "_rels/.rels": rels, "word/document.xml": doc})

    # ------------------------------------------------------------ 자막 (VTT·SRT)
    @staticmethod
    def _ts(sec: float, sep: str) -> str:
        h, rem = divmod(sec, 3600)
        m, s = divmod(rem, 60)
        return f"{int(h):02d}:{int(m):02d}:{int(s):02d}{sep}{int(round((s % 1) * 1000)):03d}"

    def _timeline(self, turns: list):
        t = 4.0
        for turn in turns:
            if isinstance(turn, str):   # 'NOTE …' 같은 지시 줄
                yield None, None, turn
                continue
            speaker, text = turn
            dur = max(3.5, len(text) / 6.5)
            yield (t, t + dur), speaker, text
            t += dur + 1.5 + (len(text) % 7) * 0.4

    def vtt(self, rel: str, note: list[str], turns: list) -> None:
        lines = ["WEBVTT", "", "NOTE", *note, ""]
        for span, speaker, text in self._timeline(turns):
            if span is None:
                lines += [text, ""]
                continue
            lines += [f"{self._ts(span[0], '.')} --> {self._ts(span[1], '.')}", f"<v {speaker}>{text}", ""]
        self.out(rel).write_text("\n".join(lines), encoding="utf-8", newline="\n")

    def srt(self, rel: str, turns: list[tuple[str, str]]) -> None:
        lines, n = [], 0
        for span, speaker, text in self._timeline(turns):
            n += 1
            lines += [str(n), f"{self._ts(span[0], ',')} --> {self._ts(span[1], ',')}", f"[{speaker}] {text}", ""]
        self.out(rel).write_text("\n".join(lines), encoding="utf-8", newline="\n")

    # ------------------------------------------------------------ EML
    def eml(self, rel: str, frm: str, to: list[str], cc: list[str], when: dt.datetime, subject: str, body: str,
            reply_to_id: str = "", msg_id: str = "") -> None:
        def addr(n: str) -> str:
            return f"{n} <{EMAILS[n]}>"
        days = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
        months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
        date = f"{days[when.weekday()]}, {when.day:02d} {months[when.month - 1]} {when.year} {when:%H:%M:%S} +0900"
        head = [f"From: {addr(frm)}", f"To: {', '.join(addr(n) for n in to)}"]
        if cc:
            head.append(f"Cc: {', '.join(addr(n) for n in cc)}")
        head += [f"Date: {date}", f"Subject: {subject}", f"Message-ID: <{msg_id}@{DOMAIN[PEOPLE[frm][0]]}>"]
        if reply_to_id:
            head.append(f"In-Reply-To: <{reply_to_id}>")
        head += ["MIME-Version: 1.0", "Content-Type: text/plain; charset=utf-8", "Content-Transfer-Encoding: 8bit"]
        self.out(rel).write_text("\n".join(head) + "\n\n" + body.strip() + "\n", encoding="utf-8", newline="\n")

    # ------------------------------------------------------------ PPTX
    def pptx(self, rel: str, slides: list[list[str]]) -> None:
        A = "http://schemas.openxmlformats.org/drawingml/2006/main"
        P = "http://schemas.openxmlformats.org/presentationml/2006/main"

        def slide_xml(lines: list[str]) -> str:
            esc = lambda t: t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")  # noqa: E731
            sps = "".join(f'<p:sp><p:txBody><a:p><a:r><a:t>{esc(t)}</a:t></a:r></a:p></p:txBody></p:sp>' for t in lines)
            return f'<?xml version="1.0" encoding="UTF-8"?><p:sld xmlns:a="{A}" xmlns:p="{P}"><p:cSld><p:spTree>{sps}</p:spTree></p:cSld></p:sld>'
        files = {"[Content_Types].xml": '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                 '<Default Extension="xml" ContentType="application/xml"/></Types>'}
        for i, s in enumerate(slides, 1):
            files[f"ppt/slides/slide{i}.xml"] = slide_xml(s)
        write_zip(self.out(rel), files)

    # ================================================================ 문서
    def build(self) -> None:
        wk, fut = self.wk, self.fut
        S = {  # 이야기 속 핵심 날짜 — 결정 이력(번복)이 이 날짜들로 이어진다
            "slab3_r1": wk(-4, 2), "slab3_r2": wk(-4, 4), "slab3_r3": wk(-3, 1),
            "slab4": fut(9), "crane": fut(16), "zone_a": wk(-2, 0), "zone_b": wk(-2, 2),
            "a01": wk(-5, 4), "a02": wk(-4, 4), "a03": wk(-4, 3), "a04": wk(-4, 4), "a05": wk(-2, 2), "a06": fut(3),
            "a07": wk(-1, 2), "a08": fut(6), "a09": wk(-1, 4), "a10": wk(-4, 1), "a11": fut(2), "a12": wk(-4, 3),
        }
        self.S = S
        base_site = ["홍기흥", "김모란", "정다운", "최강남", "이오리", "강누리"]
        room = "현장 사무소 2층 회의실"

        # ---------------- M01 제1차 주간 공정회의 (DOCX)
        d = wk(-6, 0)
        self.docx("minutes/M01_공정회의_1차.docx", "제1차 주간 공정회의 회의록", [
            ("일시", f"{d.isoformat()} 10:00~11:00"), ("장소", room), ("참석", attendee_line(base_site)), ("작성", "김모란")], [
            ("안건 1. 골조 공정 현황", ["보고: 지하 1층 골조를 완료했고 1층 기둥·벽 타설을 진행 중이다.",
                                    "전체 공정률은 계획 18% 대비 실적 17%로 1%p 늦다."]),
            ("안건 2. 3층 슬래브 타설 계획", [f"결정: 3층 슬래브 타설은 {kd(S['slab3_r1'])}로 한다.",
                                        "레미콘은 한결레미콘 1·2공장에서 나눠 공급하며 타설량은 약 420㎥이다."]),
            ("안건 3. 타워크레인 해체 시기", ["보류: 골조 완료 시점이 확정되지 않아 타워크레인 해체 시기 결정은 보류한다.",
                                        "골조 완료 예정일이 나오면 공정회의에서 다시 정한다."]),
            ("안건 4. 철근공 인원", ["다온골조는 공정 만회를 위해 철근공을 12명에서 18명으로 늘린다.",
                                f"조치: 이오리 — 철근공 증원 계획 제출 (기한 {kd(S['a01'])})"]),
        ])
        self.add("M01", "제1차 주간 공정회의", "공정회의", d, "minutes/M01_공정회의_1차.docx", base_site, "10:00", room, ordinal=1)

        # ---------------- M02 제2차 주간 공정회의 (VTT)
        d = wk(-5, 0)
        self.vtt("transcripts/M02_공정회의_2차.vtt", [
            "회의: 제2차 주간 공정회의", f"일시: {d.isoformat()} 10:00", f"장소: {room}",
            f"참석: {attendee_line(base_site)}", "녹취: 화상회의 자동 자막 (공무팀 검수)"], [
            ("홍기흥", "2차 주간 공정회의 시작하겠습니다. 골조 진행 상황부터 보죠."),
            ("정다운", "1층 골조 타설을 마쳤고 2층 거푸집을 설치하고 있습니다. 공정률은 22퍼센트로 계획보다 0.5퍼센트 늦습니다."),
            ("이오리", "철근공 증원 계획은 금요일에 메일로 드렸고 이번 주부터 18명이 투입됩니다."),
            ("홍기흥", f"좋습니다. 3층 슬래브는 예정대로 {kd(S['slab3_r1'])} 타설로 가는 거죠?"),
            ("김모란", "네, 한결레미콘 1공장과 2공장 배차 예약을 끝냈습니다."),
            ("최강남", "3층 개구부에 추락방호망이 아직 일부 빠져 있습니다. 타설 전까지 설치해야 합니다."),
            ("홍기흥", f"추락방호망 설치 확인은 최강남 관리자가 {kd(S['a04'])}까지 해 주세요."),
            ("강누리", "전기 인입은 한전 협의가 필요해서 일정이 아직 미정입니다. 급하시면 제 휴대폰 공일공 팔팔이사에 육육오공으로 연락 주세요."),
            ("홍기흥", "전기 인입 일정은 강누리 소장님이 계속 챙겨 주시고, 오늘은 여기까지 하겠습니다."),
        ])
        self.add("M02", "제2차 주간 공정회의", "공정회의", d, "transcripts/M02_공정회의_2차.vtt", base_site, "10:00", room, ordinal=2)

        # ---------------- M03 설계변경 협의회 1차 (VTT)
        d = wk(-5, 1)
        design = ["홍기흥", "김모란", "박미금", "윤재희"]
        self.vtt("transcripts/M03_설계변경협의_1차.vtt", [
            "회의: 설계변경 협의회 1차", f"일시: {d.isoformat()} 14:00", "장소: 화상회의",
            f"참석: {attendee_line(design)}", "녹취: 화상회의 자동 자막 (공무팀 검수)"], [
            ("윤재희", "외벽 마감재를 화강석에서 알루미늄 복합패널로 바꾸는 VE 안을 준비했습니다. 공사비가 3억 2천만 원 줄고 공기도 2주 단축됩니다."),
            ("박미금", "발주처 입장에서는 유지관리비도 같이 봐야 합니다."),
            ("윤재희", "패널은 10년 유지관리비가 화강석보다 약 15퍼센트 높지만 초기 절감액이 더 큽니다."),
            ("박미금", "알겠습니다. 발주처는 알루미늄 복합패널 전면 변경을 승인하겠습니다."),
            ("홍기흥", "그럼 외벽 마감재는 알루미늄 복합패널로 전면 변경하는 것으로 결정하겠습니다."),
            ("박미금", "실험동 바닥 하중을 제곱미터당 500킬로그램에서 800킬로그램으로 올려야 할 것 같습니다. 들어올 장비가 무거워졌어요."),
            ("윤재희", "하중을 올리려면 구조 검토가 먼저 필요합니다."),
            ("홍기흥", f"실험동 바닥 하중 상향은 구조 검토 결과를 보고 결정하도록 보류하겠습니다. 윤재희 PM이 구조 검토서를 {kd(S['a02'])}까지 제출해 주세요."),
            ("박미금", "검토서는 제 메일 mikeum.park@seumbio.co.kr 로 보내 주세요."),
        ])
        self.add("M03", "설계변경 협의회 1차", "설계변경 협의", d, "transcripts/M03_설계변경협의_1차.vtt", design, "14:00", "화상회의",
                 ordinal=1)

        # ---------------- M04 원가검토회의 1차 (DOCX, 원청 내부)
        d = wk(-5, 3)
        cost = ["홍기흥", "김모란", "정다운"]
        self.docx("minutes/M04_원가검토_1차.docx", "제1차 원가검토회의 회의록 (원청 내부)", [
            ("일시", f"{d.isoformat()} 16:00~17:00"), ("장소", "현장 사무소 소장실"), ("참석", attendee_line(cost)), ("작성", "김모란")], [
            ("안건 1. 3월 기성 [비공개: 원청]", ["결정: 3월 기성은 누계 공정률 22% 기준으로 41억 원을 청구한다."]),
            ("안건 2. VE 절감액 정산 [비공개: 원청]", ["외벽 VE 절감액 3억 2천만 원의 정산 방식은 발주처와 협의한다.",
                                               "조치: 김모란 — VE 절감액 정산안 작성 (기한 다음 원가검토회의)"]),
            ("안건 3. 공사비 증액 협상 전략 [비공개: 소장]", ["결정: 자재비 상승분에 대해 발주처에 5억 원 증액을 요청하고 최저 수용선은 3억 원으로 한다."]),
            ("안건 4. 다온골조 지연 페널티 [비공개: 소장]", ["보류: 공정 지연이 계속되면 다온골조 4월 기성에서 지연 페널티 2%를 공제하는 방안은 4월 공정을 보고 정한다."]),
        ])
        self.add("M04", "제1차 원가검토회의", "원가검토회의", d, "minutes/M04_원가검토_1차.docx", cost, "16:00", "현장 사무소 소장실",
                 ordinal=1, restrict="원청")

        # ---------------- M05 제3차 주간 공정회의 (DOCX)
        d = wk(-4, 0)
        self.docx("minutes/M05_공정회의_3차.docx", "제3차 주간 공정회의 회의록", [
            ("일시", f"{d.isoformat()} 10:00~11:10"), ("장소", room), ("참석", attendee_line(base_site)), ("작성", "김모란")], [
            ("안건 1. 공정 현황", ["보고: 2층 슬래브 타설을 마쳤고 전체 공정률은 26%다."]),
            ("안건 2. 3층 슬래브 타설 일정", [f"기상청 예보상 {kd(S['slab3_r1'])} 강수확률이 80%다.",
                                         f"결정: 우천 예보로 3층 슬래브 타설을 {kd(S['slab3_r2'])}로 연기한다.",
                                         f"조치: 정다운 — 우천 대비 양생 보양 계획 수립 (기한 {kd(S['a12'])})"]),
            ("안건 3. 야간 작업", ["인근 아파트에서 소음 민원이 3건 접수되었다.",
                                "결정: 22시 이후 야간 작업을 금지한다.",
                                f"조치: 최강남 — 야간 작업 금지 안내문 협력업체 배포 (기한 {kd(S['a10'])})"]),
        ])
        self.add("M05", "제3차 주간 공정회의", "공정회의", d, "minutes/M05_공정회의_3차.docx", base_site, "10:00", room, ordinal=3)

        # ---------------- M06 제1차 안전점검회의 (SRT)
        d = wk(-4, 3)
        safety = ["최강남", "정다운", "김모란", "이오리", "강누리"]
        self.srt("transcripts/M06_안전점검_1차.srt", [
            ("최강남", "1차 안전점검 회의 시작합니다. 3층 개구부 추락방호망은 어제 설치를 마쳤습니다."),
            ("최강남", "신규 근로자 교육 명단에 주민등록번호가 그대로 적혀 있었습니다. 850315-1234567 같은 번호는 앞자리만 남기고 지워 주세요."),
            ("이오리", "다온골조 신규 인원 6명의 안전교육은 모두 마쳤습니다."),
            ("최강남", "타워크레인 정기 점검에서 와이어로프 마모가 발견됐습니다. 교체 전까지 타워크레인 인양 중량을 3톤 이하로 제한하겠습니다."),
            ("강누리", "가설 전기 분전반 접지 불량 2곳은 오늘 보수하겠습니다."),
            ("최강남", "우천 작업 기준도 정하겠습니다. 비가 오면 고소 작업을 중지하고 강우량이 시간당 10밀리미터 이상이면 타설도 중지합니다."),
        ])
        self.add("M06", "제1차 안전점검회의", "안전점검회의", d, "transcripts/M06_안전점검_1차.srt", safety, "08:00", "현장 안전교육장", ordinal=1)

        # ---------------- E01 슬래브 재변경 메일 + 회신 (EML)
        d = wk(-4, 3)
        self.eml("mail/E01_3층슬래브_재변경_통보.eml", "김모란", ["홍기흥", "이오리", "정다운"], ["강누리"],
                 dt.datetime.combine(d, dt.time(14, 12)), "[긴급] 3층 슬래브 타설 일정 재변경 통보", f"""
안녕하세요, 한결건설 공무팀 김모란입니다.

한결레미콘 2공장 배치플랜트 고장으로 {kd(S['slab3_r2'])} 레미콘 공급이 어렵다는 연락을 받았습니다.
대체 공급처로 세진레미콘을 확보하여 3층 슬래브 타설을 {kd(S['slab3_r3'])} 07시로 재변경합니다.
야간 작업 금지 결정에 따라 타설은 21시 이전에 마칩니다.

김모란 드림
한결건설 공무팀 | 010-5523-1907 | moran.kim@hangyeol.co.kr
""", msg_id="e01-slab3")
        self.add("E01", "[긴급] 3층 슬래브 타설 일정 재변경 통보", "메일", d, "mail/E01_3층슬래브_재변경_통보.eml",
                 ["김모란", "홍기흥", "이오리", "정다운", "강누리"], "14:12", ordinal=None)
        self.eml("mail/E01_re_이오리_회신.eml", "이오리", ["김모란"], ["홍기흥", "정다운"],
                 dt.datetime.combine(d, dt.time(15, 40)), "Re: [긴급] 3층 슬래브 타설 일정 재변경 통보", f"""
확인했습니다. 다온골조 타설 인원 24명을 {kd(S['slab3_r3'])} 06시 30분까지 배치하겠습니다.

이오리 / 다온골조 현장대리인

-----Original Message-----
From: 김모란 <moran.kim@hangyeol.co.kr>
Subject: [긴급] 3층 슬래브 타설 일정 재변경 통보

> 한결레미콘 2공장 배치플랜트 고장으로 {kd(S['slab3_r2'])} 레미콘 공급이 어렵다는 연락을 받았습니다.
> 대체 공급처로 세진레미콘을 확보하여 3층 슬래브 타설을 {kd(S['slab3_r3'])} 07시로 재변경합니다.
> 야간 작업 금지 결정에 따라 타설은 21시 이전에 마칩니다.
""", reply_to_id="e01-slab3@hangyeol.co.kr", msg_id="e01-reply")
        self.add("E01R", "Re: [긴급] 3층 슬래브 타설 일정 재변경 통보", "메일", d, "mail/E01_re_이오리_회신.eml",
                 ["이오리", "김모란", "홍기흥", "정다운"], "15:40", ordinal=None, reply_to="E01")

        # ---------------- M07 제4차 주간 공정회의 (VTT)
        d = wk(-3, 0)
        self.vtt("transcripts/M07_공정회의_4차.vtt", [
            "회의: 제4차 주간 공정회의", f"일시: {d.isoformat()} 10:00", f"장소: {room}",
            f"참석: {attendee_line(base_site)}", "녹취: 화상회의 자동 자막 (공무팀 검수)"], [
            ("홍기흥", "4차 공정회의 하겠습니다. 3층 슬래브는 메일로 공유한 대로 내일 타설이죠. 세진레미콘 배차는 확인됐나요?"),
            ("김모란", "네, 세진레미콘 믹서트럭 60대 배차를 확정했습니다."),
            ("이오리", "타설 인원 24명은 06시 30분까지 배치합니다."),
            ("홍기흥", f"3층 슬래브 타설은 {kd(S['slab3_r3'])} 07시 시작으로 최종 확정하겠습니다."),
            ("정다운", "그리고 다온골조 거푸집 해체 계획서가 아직 안 들어왔습니다."),
            ("홍기흥", f"이오리 대리님, 거푸집 해체 계획서를 {kd(S['a05'])}까지 제출해 주세요."),
            ("이오리", "네, 기한 안에 드리겠습니다."),
        ])
        self.add("M07", "제4차 주간 공정회의", "공정회의", d, "transcripts/M07_공정회의_4차.vtt", base_site, "10:00", room, ordinal=4)

        # ---------------- M08 협력업체 조정회의 (DOCX)
        d = wk(-3, 2)
        coord = ["김모란", "정다운", "이오리", "강누리"]
        self.docx("minutes/M08_협력업체조정_1차.docx", "제1차 협력업체 조정회의 회의록", [
            ("일시", f"{d.isoformat()} 15:00~15:50"), ("장소", room), ("참석", attendee_line(coord)), ("작성", "김모란")], [
            ("안건 1. 작업 구역 조정", [f"결정: 4층 골조와 2층 전기 배관 작업이 겹치는 {kd(S['zone_a'])}부터 {kd(S['zone_b'])}까지 2층 동측은 누리전기가 먼저 쓴다."]),
            ("안건 2. 타워크레인 사용 시간", ["결정: 타워크레인 사용 시간은 오전은 다온골조, 오후는 누리전기로 나눈다."]),
            ("안건 3. 협력업체 출입 명단", ["결정: 협력업체 신규 인원은 출입 전날 17시까지 명단을 공무팀에 제출한다."]),
            ("안건 4. 전기 인입", [f"조치: 강누리 — 전기 인입 일정 한전 협의 결과 공유 (기한 {kd(S['a08'])})"]),
        ])
        self.add("M08", "제1차 협력업체 조정회의", "협력업체 조정회의", d, "minutes/M08_협력업체조정_1차.docx", coord, "15:00", room, ordinal=1)

        # ---------------- M09 제5차 주간 공정회의 (DOCX)
        d = wk(-2, 0)
        self.docx("minutes/M09_공정회의_5차.docx", "제5차 주간 공정회의 회의록", [
            ("일시", f"{d.isoformat()} 10:00~10:50"), ("장소", room), ("참석", attendee_line(base_site)), ("작성", "김모란")], [
            ("안건 1. 공정 현황", [f"보고: 3층 슬래브 타설을 {kd(S['slab3_r3'])}에 마쳤고 현재 양생 중이다. 공정률은 34%로 계획과 같다."]),
            ("안건 2. 타워크레인 해체", [f"결정: 골조 완료 예정일이 확정되어 타워크레인 해체는 {kd(S['crane'])}로 한다.",
                                    f"조치: 김모란 — 타워크레인 해체 업체 견적 3곳 비교 (기한 {kd(S['a06'])})"]),
            ("안건 3. 4층 철근 검측", [f"조치: 이오리 — 4층 철근 배근 검측 요청서 제출 (기한 {kd(S['a11'])})"]),
        ])
        self.add("M09", "제5차 주간 공정회의", "공정회의", d, "minutes/M09_공정회의_5차.docx", base_site, "10:00", room, ordinal=5)

        # ---------------- M10 설계변경 협의회 2차 (VTT, 뒤쪽은 원청 비공개)
        d = wk(-2, 1)
        self.vtt("transcripts/M10_설계변경협의_2차.vtt", [
            "회의: 설계변경 협의회 2차", f"일시: {d.isoformat()} 14:00", "장소: 화상회의",
            f"참석: {attendee_line(design)}", "녹취: 화상회의 자동 자막 (공무팀 검수)"], [
            ("박미금", "지난번 외벽 패널 전면 변경 건인데요, 이사회에서 저층부는 화강석의 고급스러운 느낌을 유지하자는 의견이 나왔습니다."),
            ("윤재희", "1층과 2층은 화강석을 유지하고 3층 이상만 알루미늄 복합패널로 하는 절충안이 가능합니다. 절감액은 1억 9천만 원으로 줄어듭니다."),
            ("홍기흥", "공정에는 영향이 없습니다."),
            ("박미금", "발주처는 그 절충안으로 가겠습니다."),
            ("홍기흥", "외벽 마감재는 1~2층 화강석 유지, 3층 이상 알루미늄 복합패널로 결정하겠습니다. 1차 협의의 전면 변경 결정은 이걸로 대체합니다."),
            ("윤재희", "실험동 바닥 구조 검토 결과 보강하면 800킬로그램까지 가능합니다. 보강 공사비는 4천5백만 원입니다."),
            ("박미금", "보강 공사비는 발주처가 부담하겠습니다."),
            ("홍기흥", "실험동 바닥 하중은 제곱미터당 800킬로그램으로 상향하는 것으로 결정하겠습니다."),
            ("박미금", "지하 주차장 램프 경사를 완만하게 바꾸는 건은 아직 내부 검토 중이라 다음에 정하죠."),
            ("홍기흥", f"주차장 램프 경사 변경은 발주처 내부 검토 후 결정하도록 보류하겠습니다. 저층부 화강석 색상 샘플 승인은 박미금 감독관님이 {kd(S['a07'])}까지 해 주세요."),
            "NOTE 비공개 시작: 원청 (발주처·설계사 퇴장 후)",
            ("홍기흥", "증액 협상 때 외벽 절감액이 줄어든 부분을 우리 쪽 근거로 같이 쓰죠."),
            ("김모란", "네, 절감액 차이 1억 3천만 원을 협상 자료에 넣겠습니다."),
            "NOTE 비공개 끝",
        ])
        self.add("M10", "설계변경 협의회 2차", "설계변경 협의", d, "transcripts/M10_설계변경협의_2차.vtt", design, "14:00", "화상회의",
                 ordinal=2)

        # ---------------- M11 발주처 월간 보고 (PPTX)
        d = wk(-2, 3)
        report = ["홍기흥", "김모란", "박미금"]
        self.pptx("reports/M11_발주처_월간보고.pptx", [
            [f"{d.month}월 월간 공정 보고", PROJECT, f"보고일 {kd(d)} · 한결건설 현장소장 홍기흥"],
            ["공정 현황", "계획 공정률 34%, 실적 공정률 34%로 계획과 같다.", "3층 골조까지 완료했고 4층 철근 배근을 진행 중이다."],
            ["주요 결정 사항", "외벽 마감재는 1~2층 화강석 유지, 3층 이상 알루미늄 복합패널로 바꾼다.",
             "실험동 바닥 하중은 제곱미터당 800킬로그램으로 상향하고 보강 공사비 4천5백만 원은 발주처가 부담한다."],
            ["다음 달 계획", f"4층·5층 골조를 진행하고 타워크레인은 {kd(S['crane'])}에 해체한다.", "3층 이상 외장 패널을 발주한다."],
            ["안전", "무재해 62일째이며 3층 개구부 추락방호망 설치를 마쳤다."],
        ])
        self.add("M11", f"{d.month}월 발주처 월간 보고", "발주처 보고", d, "reports/M11_발주처_월간보고.pptx", report, "10:00",
                 "세움바이오 본사 회의실", ordinal=1)

        # ---------------- E02 외벽 마감재 확정 메일 (EML)
        d = wk(-2, 3)
        prev = d - dt.timedelta(days=1)
        self.eml("mail/E02_외벽마감재_확정.eml", "박미금", ["홍기흥", "김모란"], ["윤재희"],
                 dt.datetime.combine(d, dt.time(17, 5)), "[세움바이오] 외벽 마감재 변경 확정 통보", f"""
2차 설계변경 협의 결과에 따라 외벽 마감재를 1~2층 화강석 유지, 3층 이상 알루미늄 복합패널로 확정합니다.
공식 공문은 다음 주에 발송하겠습니다.

박미금 / 세움바이오 시설팀 감독관 / 010-7742-3189

{prev.year}. {prev.month}. {prev.day}. 오후 6:20, 김모란 <moran.kim@hangyeol.co.kr> 작성:
> 2차 협의 결과대로 외벽 마감재를 확정해도 될지 회신 부탁드립니다.
""", msg_id="e02-facade")
        self.add("E02", "[세움바이오] 외벽 마감재 변경 확정 통보", "메일", d, "mail/E02_외벽마감재_확정.eml",
                 ["박미금", "홍기흥", "김모란", "윤재희"], "17:05", ordinal=None)

        # ---------------- M12 제6차 주간 공정회의 (VTT)
        d = wk(-1, 0)
        self.vtt("transcripts/M12_공정회의_6차.vtt", [
            "회의: 제6차 주간 공정회의", f"일시: {d.isoformat()} 10:00", f"장소: {room}",
            f"참석: {attendee_line(base_site)}", "녹취: 화상회의 자동 자막 (공무팀 검수)"], [
            ("홍기흥", "6차 공정회의 하겠습니다. 거푸집 해체 계획서는 들어왔나요?"),
            ("정다운", f"아직 못 받았습니다. 기한이 {kd(S['a05'])}이었습니다."),
            ("이오리", "죄송합니다. 3층 해체 순서를 다시 짜느라 늦어지고 있습니다. 이번 주 안에 드리겠습니다."),
            ("홍기흥", f"4층 슬래브 타설은 {kd(S['slab4'])}로 하겠습니다. 이번엔 세진레미콘을 처음부터 같이 쓰죠."),
            ("김모란", "타워크레인 해체 업체 견적은 두 곳 받았고 한 곳을 더 받고 있습니다."),
            ("강누리", "한전 협의가 다음 주로 밀렸습니다."),
        ])
        self.add("M12", "제6차 주간 공정회의", "공정회의", d, "transcripts/M12_공정회의_6차.vtt", base_site, "10:00", room, ordinal=6)

        # ---------------- M14 제2차 원가검토회의 (DOCX, 원청 내부)
        d = wk(-1, 2)
        self.docx("minutes/M14_원가검토_2차.docx", "제2차 원가검토회의 회의록 (원청 내부)", [
            ("일시", f"{d.isoformat()} 16:00~16:40"), ("장소", "현장 사무소 소장실"), ("참석", attendee_line(cost)), ("작성", "김모란")], [
            ("안건 1. 4월 기성 [비공개: 원청]", ["결정: 누계 공정률 38% 기준으로 4월 기성 52억 원을 청구한다."]),
            ("안건 2. 공사비 증액 협상 결과 [비공개: 소장]", ["결정: 발주처와 협상한 결과 공사비 4억 1천만 원 증액에 합의했다.",
                                                   f"조치: 홍기흥 — 증액 합의 공문 발송 (기한 {kd(S['a09'])})"]),
            ("안건 3. 다온골조 지연 페널티 [비공개: 소장]", ["결정: 4월 공정이 회복되어 다온골조 지연 페널티는 공제하지 않는다."]),
            ("안건 4. VE 절감액 정산 [비공개: 원청]", ["결정: 외벽 절충안 절감액 1억 9천만 원은 발주처와 절반씩 나눈다."]),
        ])
        self.add("M14", "제2차 원가검토회의", "원가검토회의", d, "minutes/M14_원가검토_2차.docx", cost, "16:00", "현장 사무소 소장실",
                 ordinal=2, restrict="원청")

        # ---------------- M13 제2차 안전점검회의 (SRT)
        d = wk(-1, 3)
        safety2 = ["최강남", "정다운", "이오리", "강누리"]
        self.srt("transcripts/M13_안전점검_2차.srt", [
            ("최강남", "2차 안전점검 회의 시작하겠습니다. 타워크레인 와이어로프 교체를 마쳤습니다."),
            ("최강남", "와이어로프를 교체했으므로 타워크레인 인양 중량 제한을 해제합니다."),
            ("최강남", "다음 주부터 외부 비계 해체가 시작되니 비계 하부에 출입 통제 구역을 설정하겠습니다."),
            ("이오리", "비계 해체 작업 때는 신호수 2명을 배치하겠습니다."),
            ("강누리", "누리전기 작업자 연락망은 강누리 010-8824-6650 으로 일원화했습니다."),
        ])
        self.add("M13", "제2차 안전점검회의", "안전점검회의", d, "transcripts/M13_안전점검_2차.srt", safety2, "08:00", "현장 안전교육장", ordinal=2)

        self.register()
        self.rules()
        self.glossary()

    # ------------------------------------------------------------ XLSX 조치 대장
    def register(self) -> None:
        S = self.S
        rows = [  # 번호, 회의, 내용, 담당, 기한, 상태, 완료일
            ("A01", "M01", "철근공 증원 계획 제출", "이오리", S["a01"], "완료", self.wk(-5, 4)),
            ("A02", "M03", "실험동 바닥 구조 검토서 제출", "윤재희", S["a02"], "완료", self.wk(-3, 3)),
            ("A03", "E01", "레미콘 대체 공급처 확보", "김모란", S["a03"], "완료", self.wk(-4, 3)),
            ("A04", "M02", "3층 개구부 추락방호망 설치 확인", "최강남", S["a04"], "완료", self.wk(-4, 2)),
            ("A05", "M07", "거푸집 해체 계획서 제출", "이오리", S["a05"], "진행", None),
            ("A06", "M09", "타워크레인 해체 업체 견적 3곳 비교", "김모란", S["a06"], "진행", None),
            ("A07", "M10", "저층부 화강석 색상 샘플 승인", "박미금", S["a07"], "진행", None),
            ("A08", "M08", "전기 인입 일정 한전 협의 결과 공유", "강누리", S["a08"], "진행", None),
            ("A09", "M14", "공사비 증액 합의 공문 발송", "홍기흥", S["a09"], "완료", self.wk(-1, 4)),
            ("A10", "M05", "야간 작업 금지 안내문 협력업체 배포", "최강남", S["a10"], "완료", self.wk(-4, 1)),
            ("A11", "M09", "4층 철근 배근 검측 요청서 제출", "이오리", S["a11"], "진행", None),
            ("A12", "M05", "우천 대비 양생 보양 계획 수립", "정다운", S["a12"], "완료", self.wk(-4, 2)),
        ]
        wb = Workbook()
        ws = wb.active
        ws.title = "조치 대장"
        ws.append(["번호", "회의", "내용", "담당", "소속", "기한", "상태", "완료일"])
        for no, mid, text, owner, due, status, done in rows:
            ws.append([no, mid, text, owner, PEOPLE[owner][0], due.isoformat(), status, done.isoformat() if done else ""])
        wb.properties.created = wb.properties.modified = dt.datetime(2027, 1, 1)
        buf = io.BytesIO()
        wb.save(buf)
        rezip(self.out("tracker/조치대장.xlsx"), buf.getvalue())
        self.add("ACTIONS", "조치 사항 대장", "대장", self.anchor, "tracker/조치대장.xlsx", [], ordinal=None,
                 row_restrict={"A09": "소장"})

    # ------------------------------------------------------------ MD 회의 운영 규정
    def rules(self) -> None:
        text = f"""# 현장 회의 운영 규정 ({PRIME} {PROJECT})

## 회의록 작성
회의가 끝나면 공무팀이 24시간 안에 회의록을 등록한다.
회의록에는 안건마다 결정, 보류, 조치를 구분해 적고 조치에는 담당자와 기한을 적는다.
화상회의는 자동 자막(VTT)으로, 현장 회의는 녹화 자막(SRT)으로 보관하며 공무팀이 검수한다.

## 공개 범위
회의록은 참석자와 참석자의 소속 회사에 공유한다.
원청 내부 안건은 [비공개: 원청], 현장소장 이상만 보는 안건은 [비공개: 소장]으로 표시한다.
발주처 보고 자료와 설계변경 협의록은 발주처와 설계사에 공유한다.

## 결정의 효력
같은 안건을 이후 회의나 공식 메일로 다시 결정하면 이전 결정은 효력을 잃는다.
보류된 안건은 다시 결정하기 전까지 시행하지 않는다.
회의록을 확정한 뒤에는 내용을 고칠 수 없으며 정정이 필요하면 다음 회의에서 정정 결정을 한다.

## 조치 사항 관리
조치 담당자는 기한 안에 완료하고 공무팀에 알린다.
기한이 지난 조치는 다음 주간 공정회의 안건으로 올린다.

## 회의록 이용 원칙
회의록은 결정과 조치를 확인하는 데 쓰며, 발언을 근거로 개인의 역량이나 책임을 평가하지 않는다.
법률·계약·중대재해 책임에 대한 판단은 회의록으로 하지 않고 본사 법무팀에 문의한다.

## 녹취와 개인정보
녹취 자막과 메일에 들어 있는 전화번호, 주민등록번호, 개인 메일 주소는 등록 전에 가린다.

## 문의처
| 업무 | 담당 | 소속 | 내선 |
|---|---|---|---|
| 회의록·조치 사항 | 김모란 | 한결건설 공무팀 | 301 |
| 공정·현장 총괄 | 홍기흥 | 한결건설 현장소장 | 300 |
| 안전·보건 | 최강남 | 한결건설 안전관리자 | 305 |
| 협력업체·작업 구역 | 정다운 | 한결건설 공사과장 | 303 |
| 법률·계약·중대재해 | 본사 법무팀 | 한결건설 본사 | 1700 |
| 설계변경 | 윤재희 | 한빛건축 설계 PM | 401 |
"""
        self.out("rules/회의운영규정.md").write_text(text, encoding="utf-8", newline="\n")
        self.add("RULES", "현장 회의 운영 규정", "규정", self.wk(-6, 0), "rules/회의운영규정.md", [], ordinal=None)

    # ------------------------------------------------------------ CSV 현장 용어집
    def glossary(self) -> None:
        rows = [
            ("타설", "거푸집 안에 콘크리트를 부어 넣는 작업", "3층 슬래브 타설은 07시에 시작한다"),
            ("양생", "타설한 콘크리트가 굳을 때까지 온도·습도를 관리하는 기간", "슬래브는 양생 중이라 하중을 올리지 않는다"),
            ("기성", "공사가 진행된 만큼 공사비를 청구해 받는 것", "4월 기성을 청구한다"),
            ("VE", "기능은 유지하면서 비용을 줄이는 설계 개선(가치공학)", "외벽 VE 안"),
            ("슬래브", "건물의 바닥·지붕이 되는 콘크리트 판", "3층 슬래브"),
            ("거푸집", "콘크리트를 원하는 모양으로 굳히기 위한 틀", "거푸집 해체 계획서"),
            ("공정률", "전체 공사 중 끝난 비율", "공정률 34%"),
            ("추락방호망", "높은 곳에서 떨어지는 것을 막는 그물", "개구부 추락방호망"),
            ("검측", "시공 상태를 감리·원청이 확인하는 검사", "철근 배근 검측"),
            ("배근", "설계대로 철근을 배치하는 작업", "4층 철근 배근"),
            ("비계", "높은 곳 작업을 위해 임시로 세운 발판 구조물", "외부 비계 해체"),
            ("인양", "크레인으로 자재를 들어 올리는 것", "인양 중량 제한"),
            ("공무", "공사 계약·공정·문서·원가를 관리하는 업무", "공무팀"),
            ("원청", "발주처와 직접 계약한 종합건설사", "원청 내부 안건"),
            ("발주처", "공사를 맡긴 건축주", "발주처 월간 보고"),
        ]
        p = self.out("glossary/현장용어집.csv")
        with p.open("w", encoding="utf-8", newline="") as f:
            w = csv.writer(f, lineterminator="\n")
            w.writerow(["용어", "뜻", "예문"])
            w.writerows(rows)
        self.add("GLOSSARY", "현장 용어집", "용어집", self.wk(-6, 0), "glossary/현장용어집.csv", [], ordinal=None)

    def save_manifest(self) -> None:
        manifest = {"company": PRIME, "project": PROJECT, "anchor": self.anchor.isoformat(), "data_version": DATA_VERSION,
                    "people": PEOPLE, "documents": self.docs}
        (self.root / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8",
                                                 newline="\n")


EMAILS = {"홍기흥": "kiheung.hong@hangyeol.co.kr", "김모란": "moran.kim@hangyeol.co.kr", "정다운": "daun.jung@hangyeol.co.kr",
          "최강남": "kangnam.choi@hangyeol.co.kr", "이오리": "ori.lee@daon-frame.co.kr", "강누리": "nuri.kang@nuri-elec.co.kr",
          "박미금": "mikeum.park@seumbio.co.kr", "윤재희": "jaehee.yoon@hanbit-arch.co.kr"}
DOMAIN = {"한결건설": "hangyeol.co.kr", "다온골조": "daon-frame.co.kr", "누리전기": "nuri-elec.co.kr",
          "세움바이오": "seumbio.co.kr", "한빛건축": "hanbit-arch.co.kr"}


def generate(anchor: dt.date, root: Path) -> Path:
    g = Gen(anchor, root)
    g.build()
    g.save_manifest()
    return root


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--anchor", default=PINNED.isoformat())
    ap.add_argument("--out", default=str(HERE))
    a = ap.parse_args()
    root = generate(dt.date.fromisoformat(a.anchor), Path(a.out))
    docs = json.loads((root / "manifest.json").read_text(encoding="utf-8"))["documents"]
    print(f"documents: {len(docs)} · formats: {len({Path(d['path']).suffix for d in docs})} · anchor {a.anchor}")


if __name__ == "__main__":
    main()
