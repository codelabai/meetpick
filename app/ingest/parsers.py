"""문서 파서 8종 → 공통 Element. (Day024 공통 Element, Day026 DOCX·XLSX·PPTX·CSV)

meetpick 이 새로 다루는 형식은 '말'을 기록한 파일이다.
  VTT  화상회의 자동 자막 — `NOTE` 블록에 회의 메타데이터, `<v 화자>` 태그에 발언자, 큐마다 시각
  SRT  현장 녹화 자막    — 번호·시각·`[화자] 발언`. 메타데이터가 파일에 없어 매니페스트(회의 시스템 DB)에서 받는다
  EML  메일 스레드        — 헤더가 메타데이터. 회신 메일의 인용(>, -----Original Message-----)을 걷어내야
                           같은 문장이 메일마다 반복 색인되지 않는다

Element.kind : section(안건·구역) · turn(발언 한 개) · slide · mail · table_row
Element.restrict : 구역 비공개('원청'·'소장'). DOCX 는 안건 제목의 [비공개: …], VTT 는 NOTE 비공개 시작/끝
Element.meta : 원본 위치(형식·안건 번호·화자·시각·행 번호) — 인용 카드에 그대로 보여 준다
"""
from __future__ import annotations

import csv
import email
import re
import zipfile
from dataclasses import dataclass, field
from email import policy
from email.utils import getaddresses, parsedate_to_datetime
from pathlib import Path
from xml.etree import ElementTree as ET

from openpyxl import load_workbook


@dataclass
class Element:
    kind: str
    heading: str
    text: str
    restrict: str | None = None
    meta: dict = field(default_factory=dict)


@dataclass
class Parsed:
    elements: list[Element]
    file_meta: dict = field(default_factory=dict)   # 파일 안에 들어 있던 메타데이터(VTT NOTE·DOCX 머리 표·메일 헤더)


SECRET_RE = re.compile(r"\[비공개:\s*(원청|소장)\]")
AGENDA_RE = re.compile(r"^안건\s*(\d+)\.\s*(.+)$")


# ---------------------------------------------------------------- DOCX 회의록 (머리 표 = 메타데이터, Heading1 = 안건)
W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _w_text(p: ET.Element) -> str:
    return "".join(t.text or "" for t in p.iter(f"{W_NS}t")).strip()


def parse_docx(path: Path) -> Parsed:
    root = ET.fromstring(zipfile.ZipFile(path).read("word/document.xml"))
    body = root.find(f"{W_NS}body")
    out: list[Element] = []
    meta: dict = {}
    heading, buf, restrict, no, seen_table = "개요", [], None, None, False

    def flush():
        if text := "\n".join(buf).strip():
            out.append(Element("section", heading, text, restrict, {"format": "DOCX", "agenda_no": no}))

    for node in body:
        if node.tag == f"{W_NS}tbl" and not seen_table:
            seen_table = True
            for tr in list(node.iter(f"{W_NS}tr"))[1:]:
                cells = [_w_text(tc) for tc in tr.iter(f"{W_NS}tc")]
                if len(cells) >= 2:
                    meta[cells[0]] = cells[1]
            continue
        if node.tag != f"{W_NS}p":
            continue
        style = node.find(f"{W_NS}pPr/{W_NS}pStyle")
        val = style.get(f"{W_NS}val", "") if style is not None else ""
        text = _w_text(node)
        if val == "Title":
            meta.setdefault("제목", text)
        elif val.startswith("Heading"):
            flush()
            m = SECRET_RE.search(text)
            restrict = m.group(1) if m else None
            heading = SECRET_RE.sub("", text).strip()
            a = AGENDA_RE.match(heading)
            no = int(a.group(1)) if a else None
            buf = []
        elif text:
            buf.append(text)
    flush()
    return Parsed(out, meta)


# ---------------------------------------------------------------- VTT (WebVTT 화상회의 자막)
TS = r"(\d{2}:\d{2}:\d{2}[.,]\d{3})"
CUE_RE = re.compile(TS + r"\s*-->\s*" + TS)
VOICE_RE = re.compile(r"^<v\s+([^>]+)>(.*)$")
NOTE_SECRET_RE = re.compile(r"^NOTE\s+비공개\s*시작:\s*(원청|소장)")


def _sec(ts: str) -> float:
    h, m, s = ts.replace(",", ".").split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


def parse_vtt(path: Path) -> Parsed:
    blocks = re.split(r"\n\s*\n", path.read_text(encoding="utf-8").strip())
    if not blocks or not blocks[0].startswith("WEBVTT"):
        raise ValueError("WEBVTT 머리말이 없습니다")
    meta, out, restrict = {}, [], None
    for b in blocks[1:]:
        lines = b.strip().splitlines()
        if lines[0].startswith("NOTE"):
            if m := NOTE_SECRET_RE.match(lines[0]):
                restrict = m.group(1)
            elif lines[0].startswith("NOTE 비공개 끝"):
                restrict = None
            else:
                for l in lines[1:]:
                    k, _, v = l.partition(":")
                    meta[k.strip()] = v.strip()
            continue
        cue = next((CUE_RE.search(l) for l in lines if CUE_RE.search(l)), None)
        if not cue:
            continue
        text_lines = [l for l in lines if not CUE_RE.search(l) and not l.strip().isdigit()]
        raw = " ".join(text_lines).strip()
        m = VOICE_RE.match(raw)
        speaker, text = (m.group(1).strip(), m.group(2).strip()) if m else ("", raw)
        out.append(Element("turn", speaker, text, restrict, {"format": "VTT", "speaker": speaker,
                                                             "start": cue.group(1)[:8], "start_sec": _sec(cue.group(1))}))
    return Parsed(out, meta)


# ---------------------------------------------------------------- SRT (현장 녹화 자막)
SRT_SPK_RE = re.compile(r"^\[([^\]]+)\]\s*(.*)$")


def parse_srt(path: Path) -> Parsed:
    out = []
    for b in re.split(r"\n\s*\n", path.read_text(encoding="utf-8").strip()):
        lines = b.strip().splitlines()
        cue = next((CUE_RE.search(l) for l in lines if CUE_RE.search(l)), None)
        if not cue:
            continue
        raw = " ".join(l for l in lines if not CUE_RE.search(l) and not l.strip().isdigit()).strip()
        m = SRT_SPK_RE.match(raw)
        speaker, text = (m.group(1), m.group(2)) if m else ("", raw)
        out.append(Element("turn", speaker, text, None, {"format": "SRT", "speaker": speaker,
                                                         "start": cue.group(1)[:8], "start_sec": _sec(cue.group(1))}))
    return Parsed(out, {})


# ---------------------------------------------------------------- EML (메일: 헤더 = 메타데이터, 인용 제거)
QUOTE_START_RE = re.compile(r"^(-{3,}\s*Original Message\s*-{3,}|.*\d{4}\.\s*\d{1,2}\.\s*\d{1,2}\..*작성:\s*$|On .* wrote:\s*$)")


def strip_quoted(body: str) -> tuple[str, int]:
    """회신 메일에서 인용된 원문을 걷어낸다. (본문, 걷어낸 줄 수)"""
    kept, dropped, quoting = [], 0, False
    for line in body.splitlines():
        if quoting or QUOTE_START_RE.match(line.strip()) or line.lstrip().startswith(">"):
            quoting = quoting or bool(QUOTE_START_RE.match(line.strip()))
            dropped += bool(line.strip())
            continue
        kept.append(line)
    return "\n".join(kept).strip(), dropped


def parse_eml(path: Path) -> Parsed:
    msg = email.message_from_bytes(path.read_bytes(), policy=policy.default)
    body = msg.get_body(preferencelist=("plain",)).get_content()
    text, dropped = strip_quoted(body)
    sent = parsedate_to_datetime(msg["Date"])
    people = lambda h: [n for n, _ in getaddresses([msg.get(h, "")]) if n]  # noqa: E731
    meta = {"subject": str(msg["Subject"]), "from": people("From")[0], "to": people("To"), "cc": people("Cc"),
            "sent": sent.isoformat(), "in_reply_to": msg.get("In-Reply-To", ""), "quoted_lines_removed": dropped}
    lines = [l for l in text.splitlines() if l.strip() and not l.startswith(("안녕하세요", "감사합니다"))]
    # 서명 줄(이름 / 소속 / 연락처)은 본문 근거가 아니다 — 연락처는 마스킹 후에도 근거로 쓰지 않게 뗀다
    sig = [l for l in lines if "|" in l or l.endswith("드림") or re.match(r"^[가-힣]{2,4}\s*/", l)]
    body_lines = [l for l in lines if l not in sig]
    els = [Element("mail", meta["subject"], "\n".join(body_lines), None,
                   {"format": "EML", "speaker": meta["from"], "sent": meta["sent"], "quoted_lines_removed": dropped})]
    if sig:
        els.append(Element("signature", "서명", "\n".join(sig), None, {"format": "EML", "speaker": meta["from"]}))
    return Parsed(els, meta)


# ---------------------------------------------------------------- PPTX (슬라이드 = 첫 줄 제목 + 본문)
A_NS = "{http://schemas.openxmlformats.org/drawingml/2006/main}"


def parse_pptx(path: Path) -> Parsed:
    z = zipfile.ZipFile(path)
    names = sorted((n for n in z.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)),
                   key=lambda n: int(re.search(r"(\d+)", n.rsplit("/", 1)[1]).group(1)))
    out = []
    for i, n in enumerate(names, 1):
        texts = [t.text for t in ET.fromstring(z.read(n)).iter(f"{A_NS}t") if t.text and t.text.strip()]
        if texts:
            out.append(Element("slide", texts[0], "\n".join(texts[1:]) or texts[0], None, {"format": "PPTX", "slide": i}))
    return Parsed(out, {})


# ---------------------------------------------------------------- Markdown (## 구역)
def parse_markdown(path: Path) -> Parsed:
    out, heading, buf = [], "개요", []

    def flush():
        rows = [l for l in buf if l.strip()]
        if not rows:
            return
        if rows[0].startswith("|"):  # 표는 행 단위 '열: 값' 문장으로
            header = [c.strip() for c in rows[0].strip("|").split("|")]
            for r_i, r in enumerate(rows[2:], start=2):
                cells = [c.strip() for c in r.strip("|").split("|")]
                out.append(Element("table_row", f"{heading} — {cells[0]}", " / ".join(f"{k}: {v}" for k, v in zip(header, cells)),
                                   None, {"format": "MD", "table": heading, "row": r_i}))
        else:
            out.append(Element("section", heading, "\n".join(rows), None, {"format": "MD"}))

    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("#"):
            flush()
            heading, buf = line.lstrip("#").strip(), []
        else:
            buf.append(line)
    flush()
    return Parsed(out, {})


# ---------------------------------------------------------------- 표 (XLSX·CSV): 한 행 = '열: 값' 문장
def _rows(header: list[str], rows: list[list[str]], sheet: str, fmt: str) -> list[Element]:
    out = []
    for r_i, row in enumerate(rows, start=2):
        cells = dict(zip(header, row))
        text = " / ".join(f"{k}: {v}" for k, v in cells.items() if v != "")
        out.append(Element("table_row", f"{sheet} {row[0]}".strip(), text, None,
                           {"format": fmt, "sheet": sheet, "row": r_i, "cells": cells}))
    return out


def parse_xlsx(path: Path) -> Parsed:
    wb = load_workbook(path, read_only=True)
    out = []
    for ws in wb.worksheets:
        rows = [["" if v is None else str(v) for v in r] for r in ws.iter_rows(values_only=True)]
        if rows:
            out += _rows(rows[0], rows[1:], ws.title, "XLSX")
    return Parsed(out, {})


def parse_csv(path: Path) -> Parsed:
    with path.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f))
    return Parsed(_rows(rows[0], rows[1:], "", "CSV") if rows else [], {})


PARSERS = {".docx": parse_docx, ".vtt": parse_vtt, ".srt": parse_srt, ".eml": parse_eml, ".pptx": parse_pptx,
           ".md": parse_markdown, ".xlsx": parse_xlsx, ".csv": parse_csv}


def parse_file(path: Path) -> Parsed:
    try:
        parser = PARSERS[path.suffix.lower()]
    except KeyError:
        raise ValueError(f"지원하지 않는 형식: {path.suffix}") from None
    return parser(path)
