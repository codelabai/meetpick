"""지식 색인: 파일 → Element → 마스킹 → 청킹(전략 선택) → 회의 메타데이터 → 결정 기록 추출 → 임베딩·BM25. (Day024~031)

회의 메타데이터(Day029)는 세 곳에서 온다.
  매니페스트(회의 시스템 DB)  회의 ID·종류·일시·참석자·공유 범위·차수
  파일 안                     VTT NOTE 블록 · DOCX 머리 표 · 메일 헤더 — 매니페스트와 대조해 화면에 '메타데이터 출처'로 보여 준다
  내용에서 추출               안건 번호·발언자·자막 시각·결정/보류/조치 구분·결정 안건 ID

결정 기록(Record): 같은 안건이 여러 회의·메일에서 다시 결정된다. 문장마다 결정/보류/조치/보고를 가르고(제약된 스키마 추출, Day036)
결정 안건 사전으로 안건 ID 를 붙여 두면, 질문 시점에 '가장 최근 결정'과 '번복 이력'을 시간순으로 이을 수 있다.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from ..config import settings
from ..domain import Access, Principal, find_subjects, subject_name
from ..search.bm25 import BM25
from ..search.embedding import HashEmbedder
from . import chunking
from .masking import mask_pii
from .parsers import Element, parse_file

STRATEGIES = ("agenda", "turn", "fixed", "recursive", "semantic", "parent_child")
PUBLIC_DOCS = {"RULES", "GLOSSARY"}  # 현장 전원 공개
PERIODIC = {"BILL"}  # 매달 새로 정하는 안건 — 이전 결정을 '대체'하지 않는다(3월 기성 ≠ 4월 기성)

PREFIX_RE = re.compile(r"^(결정|보류|조치|보고):\s*")
DECIDE_RE = re.compile(r"(결정하겠습니다|확정하겠습니다|최종\s*확정|대체합니다|해제합니다|제한하겠습니다|재변경합니다|확정합니다|"
                       r"승인하겠습니다|금지합니다|중지합니다|설정하겠습니다|로 하겠습니다|합의했다)")
HOLD_RE = re.compile(r"보류")
TODO_RE = re.compile(r"까지\s*(제출해|해)\s*주세요")


def classify(sentence: str, fmt: str) -> str | None:
    """문장 하나 → 결정·보류·조치·보고·None. 회의록(DOCX)은 접두어로, 말(자막·메일)은 서술어로 가른다."""
    if m := PREFIX_RE.match(sentence):
        return m.group(1)
    if fmt in ("DOCX", "PPTX", "XLSX", "CSV", "MD"):
        return "보고" if fmt == "PPTX" else None
    if HOLD_RE.search(sentence):
        return "보류"
    if DECIDE_RE.search(sentence):
        return "결정"
    if TODO_RE.search(sentence):
        return "조치"
    return None


@dataclass
class Chunk:
    chunk_id: str
    doc_id: str
    title: str
    heading: str
    text: str
    kind: str
    access: Access
    meta: dict = field(default_factory=dict)
    subjects: list[str] = field(default_factory=list)
    items: list[str] = field(default_factory=list)
    search_text: str = ""
    vector: list[float] = field(default_factory=list, repr=False)

    def visible_to(self, p: Principal) -> bool:
        return self.access.ok(p)

    @property
    def restricted(self) -> bool:
        return self.access.restrict is not None

    @property
    def policy_label(self) -> str:
        return self.access.text()

    @property
    def context(self) -> str:
        """답변 생성에 넘길 본문. parent-child 전략이면 child 가 속한 parent 를 넘긴다."""
        return self.meta.get("parent") or self.text


@dataclass
class DocInfo:
    doc_id: str
    title: str
    meeting_type: str
    date: str
    time: str
    path: str
    format: str
    access: Access
    attendees: list[str]
    ordinal: int | None
    chunks: int = 0
    restricted_chunks: int = 0
    masked: dict = field(default_factory=dict)
    file_meta: dict = field(default_factory=dict)
    meta_source: str = "매니페스트"

    def visible_to(self, p: Principal) -> bool:
        return self.access.ok(p)

    def public(self) -> dict:
        return {"doc_id": self.doc_id, "title": self.title, "meeting_type": self.meeting_type, "date": self.date,
                "time": self.time, "path": self.path, "format": self.format, "attendees": self.attendees,
                "ordinal": self.ordinal, "chunks": self.chunks, "restricted_chunks": self.restricted_chunks,
                "masked": self.masked, "meta_source": self.meta_source, "policy": self.access.text(),
                "file_meta": {k: v for k, v in self.file_meta.items() if k not in ("참석", "to", "cc")}}


@dataclass
class Record:
    """결정·보류·조치·보고 한 건. 결정 이력은 같은 subject 의 Record 를 시간순으로 이은 것이다."""
    subject: str
    kind: str
    date: str
    time: str
    order: int
    doc_id: str
    meeting: str
    meeting_type: str
    chunk_id: str
    sentence: str
    speaker: str
    access: Access
    context: list[str] = field(default_factory=list)
    direct: bool = True   # 문장에 안건 이름이 직접 나오는가('이걸로 대체합니다'처럼 앞 발언에 기대는 문장은 False)

    def to_dict(self) -> dict:
        return {"subject": self.subject, "subject_name": subject_name(self.subject), "kind": self.kind, "date": self.date,
                "time": self.time, "doc_id": self.doc_id, "meeting": self.meeting, "meeting_type": self.meeting_type,
                "chunk_id": self.chunk_id, "sentence": self.sentence, "speaker": self.speaker, "context": self.context}


@dataclass
class Action:
    no: str
    meeting_id: str
    text: str
    owner: str
    org: str
    due: dt.date
    status: str
    done: str
    chunk_id: str
    access: Access

    def to_dict(self, today: dt.date) -> dict:
        left = (self.due - today).days
        return {"no": self.no, "meeting_id": self.meeting_id, "text": self.text, "owner": self.owner, "org": self.org,
                "due": self.due.isoformat(), "status": self.status, "done": self.done, "chunk_id": self.chunk_id,
                "days_left": left, "overdue": self.status != "완료" and left < 0}


NUM_RE = re.compile(r"\d+")


def _same_decision(a: str, b: str) -> bool:
    """두 결정 문장이 같은 내용인가: 날짜·수치(숫자 집합)가 같고 비어 있지 않으면 같은 결정을 다시 확인한 것으로 본다."""
    na, nb = set(NUM_RE.findall(a)), set(NUM_RE.findall(b))
    return bool(na) and na == nb


def _turn_line(e: Element) -> str:
    return f"{e.heading}: {e.text}" if e.heading else e.text


class KnowledgeIndex:
    def __init__(self, data_dir: Path | None = None, embedder: HashEmbedder | None = None, strategy: str = "agenda",
                 use_header: bool = True):
        if strategy not in STRATEGIES:
            raise ValueError(f"알 수 없는 청킹 전략: {strategy}")
        self.data_dir = data_dir or settings.data_dir
        self.embedder = embedder or HashEmbedder()
        self.strategy, self.use_header = strategy, use_header
        self.chunks: list[Chunk] = []
        self.docs: dict[str, DocInfo] = {}
        self.records: list[Record] = []
        self.actions: list[Action] = []
        self.people: dict[str, tuple[str, str]] = {}
        self.anchor = ""
        self.bm25: BM25 | None = None
        self.pg = None   # pgvector 연결 풀(pgstore.attach 가 붙인다). None 이면 벡터 유사도를 파이썬으로 계산

    # ------------------------------------------------------------ 메타데이터 → 공개 범위
    def _access(self, m: dict) -> Access:
        if m["doc_id"] in PUBLIC_DOCS:
            return Access(public=True)
        names = frozenset(m.get("attendees", []))
        orgs = frozenset({self.people[n][0] for n in names if n in self.people} | set(m.get("shared_with", [])))
        return Access(names, orgs, restrict=m.get("restrict"))

    def _meeting_meta(self, m: dict, fmt: str) -> dict:
        return {"format": fmt, "meeting_id": m["doc_id"], "meeting": m["title"], "meeting_type": m["meeting_type"],
                "date": m["date"], "time": m.get("time", ""), "ordinal": m.get("ordinal"), "attendees": m.get("attendees", [])}

    # ------------------------------------------------------------ 문서 하나
    def _load_doc(self, m: dict, accesses: dict[str, Access]) -> tuple[DocInfo, list[Chunk]]:
        path = self.data_dir / "raw" / m["path"]
        parsed = parse_file(path)
        fmt = path.suffix[1:].upper()
        access = accesses[m["doc_id"]]
        info = DocInfo(m["doc_id"], m["title"], m["meeting_type"], m["date"], m.get("time", ""), m["path"], fmt, access,
                       m.get("attendees", []), m.get("ordinal"), file_meta=parsed.file_meta,
                       meta_source={"VTT": "VTT NOTE + 매니페스트", "DOCX": "회의록 머리 표 + 매니페스트",
                                    "EML": "메일 헤더 + 매니페스트"}.get(fmt, "매니페스트(회의 시스템)"))
        base = self._meeting_meta(m, fmt)
        els = []
        for e in parsed.elements:
            if e.kind == "signature":   # 메일 서명(이름·연락처)은 근거로 쓰지 않는다
                continue
            text, counts = mask_pii(e.text)   # 색인 '전'에 가린다: 이후 어떤 단계도 원문을 보지 못한다
            for k, v in counts.items():
                info.masked[k] = info.masked.get(k, 0) + v
            e.text = text
            els.append(e)
        chunks = self._chunk(m, els, base, access)
        if m["doc_id"] == "ACTIONS":
            for c, e in zip(chunks, els):
                cells = e.meta["cells"]
                acc = accesses.get(cells["회의"], access).tighten(m.get("row_restrict", {}).get(cells["번호"]))
                c.access = acc
                c.meta.update(meeting_id=cells["회의"], owner=cells["담당"], due=cells["기한"], status=cells["상태"])
                self.actions.append(Action(cells["번호"], cells["회의"], cells["내용"], cells["담당"], cells["소속"],
                                           dt.date.fromisoformat(cells["기한"]), cells["상태"], cells.get("완료일", ""),
                                           c.chunk_id, acc))
        info.chunks = len(chunks)
        info.restricted_chunks = sum(c.restricted for c in chunks)
        return info, chunks

    def _chunk(self, m: dict, els: list[Element], base: dict, access: Access) -> list[Chunk]:
        doc_id, out = m["doc_id"], []

        def add(heading: str, text: str, kind: str, restrict: str | None, extra: dict) -> None:
            meta = {**base, **extra}
            out.append(Chunk(f"{doc_id}#{len(out)}", doc_id, m["title"], heading, text, kind, access.tighten(restrict), meta,
                             find_subjects(f"{heading} {text}")))

        rows = [e for e in els if e.kind == "table_row"]
        prose = [e for e in els if e.kind != "table_row"]
        for e in rows:   # 표의 한 행은 모든 전략에서 한 청크(행 구조는 형식의 성질이라 비교 대상이 아니다)
            add(e.heading, e.text, "table_row", e.restrict, dict(e.meta))
        s = self.strategy
        if s in ("agenda", "turn"):
            turns = [e for e in prose if e.kind == "turn"]
            for e in prose:
                if e.kind != "turn":
                    extra = {**e.meta, "agenda": e.heading if e.kind == "section" else ""}
                    if e.meta.get("speaker"):
                        extra["speakers"] = [e.meta["speaker"]]
                    for piece in ([e.text] if len(e.text) <= 500 else chunking.recursive(e.text, 400)):
                        add(e.heading, piece, e.kind, e.restrict, extra)
            if turns:
                groups = ([[t] for t in turns] if s == "turn" else
                          chunking.group_turns([{"text": t.text, "restrict": t.restrict, "el": t} for t in turns], find_subjects))
                for g in groups:
                    es = [x if isinstance(x, Element) else x["el"] for x in g]
                    speakers = list(dict.fromkeys(e.heading for e in es if e.heading))
                    subs = find_subjects(" ".join(e.text for e in es))
                    topic = subject_name(subs[0]) if subs else "발언"
                    add(f"{es[0].meta['start']} · {topic}", "\n".join(_turn_line(e) for e in es), "turns", es[0].restrict,
                        {"format": es[0].meta["format"], "speakers": speakers, "start": es[0].meta["start"],
                         "end": es[-1].meta["start"], "agenda": topic})
        else:
            segments: dict[str | None, list[str]] = {}
            for e in prose:   # 비공개 구역은 따로 이어 붙인다 — 어떤 전략이든 공개·비공개가 한 청크에 섞이면 안 된다
                segments.setdefault(e.restrict, []).append(_turn_line(e) if e.kind == "turn" else f"{e.heading}. {e.text}")
            for restrict, parts in segments.items():
                text = "\n".join(parts)
                if s == "fixed":
                    pieces = [(p, None) for p in chunking.fixed(text, 200, 30)]
                elif s == "recursive":
                    pieces = [(p, None) for p in chunking.recursive(text, 200)]
                elif s == "semantic":
                    pieces = [(p, None) for p in chunking.semantic(text, HashEmbedder("bigram").embed)]
                else:
                    pieces = [(c, p) for p, kids in chunking.parent_child(text) for c in kids]
                for piece, parent in pieces:
                    add(m["title"], piece, "piece", restrict, {"parent": parent} if parent else {})
        for c in out:
            if self.strategy == "agenda" and self.use_header and c.doc_id not in PUBLIC_DOCS | {"ACTIONS"}:
                c.search_text = f"{chunking.header(c.meta)} {c.heading} {c.text}"
            elif self.strategy == "agenda":
                c.search_text = f"{c.heading} {c.text}"
            else:
                c.search_text = c.text
        return out

    # ------------------------------------------------------------ 결정 기록 추출
    def _extract_records(self) -> None:
        self.records = []
        for c in self.chunks:
            if c.doc_id in PUBLIC_DOCS | {"ACTIONS"} or c.kind == "table_row":
                continue
            fmt = c.meta.get("format", "")
            head_subjects = find_subjects(c.heading) if fmt == "DOCX" else []
            kinds = set()
            lines = c.text.splitlines()
            sents: list[tuple[str, str]] = []   # (화자, 문장)
            for line in lines:
                spk, body = ("", line)
                if c.kind == "turns" and ": " in line:
                    spk, body = line.split(": ", 1)
                sents += [(spk or (c.meta.get("speakers") or [""])[0], s) for s in chunking.split_sentences(body)]
            for i, (spk, s) in enumerate(sents):
                kind = classify(s, fmt)
                if not kind:
                    continue
                kinds.add(kind)
                if kind in ("결정", "보류"):
                    direct = find_subjects(s)
                    subs = head_subjects or direct or c.subjects[:1]
                    if not subs:
                        continue
                    ctx = [x for j, (_, x) in enumerate(sents) if j != i][:3]
                    self.records.append(Record(subs[0], kind, c.meta["date"], c.meta.get("time", ""), len(self.records),
                                               c.doc_id, c.meta["meeting"], c.meta["meeting_type"], c.chunk_id,
                                               PREFIX_RE.sub("", s), spk, c.access, ctx, bool(direct or head_subjects)))
            c.items = sorted(kinds)
        # 같은 회의·메일 안에서 같은 안건을 여러 번 말하면(승인 → 결정) 마지막 문장 하나만 그 회의의 결정으로 남긴다
        last: dict[tuple[str, str], Record] = {}
        for r in self.records:
            prev = last.get((r.doc_id, r.subject))
            if prev is None or not ((prev.kind == "결정" and r.kind == "보류") or (prev.direct and not r.direct)):
                last[(r.doc_id, r.subject)] = r
        self.records = sorted(last.values(), key=lambda r: (r.date, r.time, r.order))

    def lineage(self, subject: str, p: Principal) -> list[dict]:
        """안건 하나의 결정 이력(보이는 기록만). 상태: 유효 · 대체됨 · 보류(미결) · 보류→결정."""
        recs = [r for r in self.records if r.subject == subject and r.access.ok(p)]
        out = []
        for i, r in enumerate(recs):
            later = [x for x in recs[i + 1:] if x.kind == "결정"]
            if subject in PERIODIC:
                status = "유효" if r.kind == "결정" else "보류(미결)"
            elif r.kind == "보류":
                status = "보류→결정" if later else "보류(미결)"
            elif not later:
                status = "유효"
            else:   # 다음 결정이 같은 내용을 다시 확인한 것(회의 결정 → 메일 확정)이면 '대체'가 아니라 '확정'이다
                status = "확정으로 이어짐" if _same_decision(r.sentence, later[0].sentence) else "대체됨"
            out.append({**r.to_dict(), "rev": i + 1, "status": status, "access": r.access.text()})
        return out

    def pending(self, p: Principal) -> list[dict]:
        """지금 보류 상태로 남은 안건(마지막 기록이 보류)."""
        subjects = list(dict.fromkeys(r.subject for r in self.records if r.access.ok(p)))
        return [lin[-1] for s in subjects if (lin := self.lineage(s, p)) and lin[-1]["status"] == "보류(미결)"]

    # ------------------------------------------------------------ 빌드
    async def build_async(self) -> "KnowledgeIndex":
        manifest = json.loads((self.data_dir / "manifest.json").read_text(encoding="utf-8"))
        self.people = {k: tuple(v) for k, v in manifest["people"].items()}
        self.anchor = manifest.get("anchor", "")
        accesses = {m["doc_id"]: self._access(m) for m in manifest["documents"]}
        accesses["ACTIONS"] = Access(public=True)   # 대장 문서 자체는 누구나 열고, 행마다 그 조치를 낸 회의의 공개 범위를 따른다
        self.actions = []
        results = await asyncio.gather(*(asyncio.to_thread(self._load_doc, m, accesses) for m in manifest["documents"]))
        self.docs, self.chunks = {}, []
        for info, chunks in results:
            self.docs[info.doc_id] = info
            self.chunks.extend(chunks)
        for c in self.chunks:
            c.vector = self.embedder.embed(c.search_text)
        self.bm25 = BM25([c.search_text for c in self.chunks])
        self._extract_records()
        return self

    def build(self) -> "KnowledgeIndex":
        return asyncio.run(self.build_async())

    def visible_docs(self, p: Principal) -> list[DocInfo]:
        return [d for d in self.docs.values() if d.visible_to(p)]

    def by_id(self) -> dict[str, Chunk]:
        return {c.chunk_id: c for c in self.chunks}

    def meetings(self, p: Principal) -> list[DocInfo]:
        """보이는 회의·메일을 날짜순으로(규정·용어집·대장 제외)."""
        return sorted((d for d in self.visible_docs(p) if d.doc_id not in PUBLIC_DOCS | {"ACTIONS"}),
                      key=lambda d: (d.date, d.time))
