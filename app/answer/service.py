"""RAG 서비스: 질문 보완(멀티턴) → 거부 정책 → 계획 → 답변 → 인용 검증 → 문의처 연결 → 기록.

API·평가·테스트가 모두 이 클래스 하나를 쓴다. 계획(plan)은 ReAct(Day023)의 생각→행동→관찰을 trace.steps 에 남긴다.

  ① 조치 경로   '내 할 일', '지연된 조치', '이오리 대리 할 일' → 조치 대장 계산 (기한·지연은 도구가 센다)
  ② 결정 이력   안건 + '언제/뭘로/바뀌었어/왜' → 같은 안건의 결정을 시간순으로 이어 '지금 유효한 결정'과 번복 이력
               '보류된 안건' → 마지막 기록이 보류인 안건
  ③ 회의 요약   '지난주 안전점검회의 정리해줘' → 자기질의 필터로 회의를 고르고 결정·보류·조치를 모은다
  ④ 검색 경로   그 밖의 질문 → 권한 → 메타데이터 필터 → BM25+벡터 → RRF → 리랭킹 → LLM 답변
  근거가 없으면 지어내지 않고 문의처(회의 운영 규정)를 붙인다.

결정 이력이 왜 따로 있나: 회의 기록 검색의 대표 실패는 '옛 결정을 답하는 것'이다. 3층 슬래브 타설일은 네 번 기록됐고,
의미 검색은 문장이 가장 비슷한 기록(대개 첫 결정)을 돌려준다. eval/compare.py 의 '번복 오답률'이 이 차이를 잰다.
"""
from __future__ import annotations

import re
import time

from ..config import settings
from ..domain import PRIME, MetaFilter, Principal, expand_query, find_subjects, parse_filter, subject_name
from ..ingest.index import Chunk, KnowledgeIndex
from ..search.retriever import meetings_in, search
from .llm import MockLLM, build_prompt, estimate_usage, make_llm, is_not_found, safe_error
from .memory import AnswerCache, ConversationStore, context_subject, rewrite_query
from .policy import CITE_RE, REFUSALS, detect_refusal, verify_citations
from .tools import actions, due_text, find_owner

NO_EVIDENCE = "열람할 수 있는 회의 기록에서 근거를 찾지 못해 답변하지 않았어요. 추측해서 안내하지 않습니다."
FOOTER = "※ 회의 기록을 근거로 안내합니다. 공식 효력은 확정된 회의록과 공문을 따릅니다."

ACTION_RE = re.compile(r"(할\s*일|조치\s*(사항)?|액션|숙제|맡은\s*(일|거|것)|담당\s*업무|기한\s*(지난|넘은)|지연된|밀린|마감\s*(임박|다가)|미완료)")
MY_RE = re.compile(r"(내|나|제|저)\s*(가|의)?\s*(할\s*일|조치|담당|맡은|숙제|액션)|^(내|나|제)\s")
OVERDUE_RE = re.compile(r"(지연|밀린|기한\s*(지난|넘은)|늦은|미완료|안\s*끝난)")
SOON_RE = re.compile(r"(이번\s*주|금주|다음\s*주|곧|임박|다가)")
LINEAGE_RE = re.compile(r"(결정|정해|정했|확정|언제|날짜|일정|바뀌|바꿨|바꾼|변경|번복|연기|최종|뭘로|무엇으로|어떻게\s*(됐|되었|돼|정)|왜|이유|"
                        r"이력|합의|지금|현재|유효|아직)")
WHY_RE = re.compile(r"(왜|이유|바뀌|바꿨|바꾼|변경|번복|연기|이력|처음|원래)")
PENDING_RE = re.compile(r"보류(된|중인|한|돼\s*있는)?\s*(안건|것|거|건|사항)?|아직\s*(안\s*정한|결정\s*안|못\s*정한)|미결|미정")
SUMMARY_RE = re.compile(r"(요약|정리해|정리\s*해\s*줘|무슨\s*(얘기|이야기|내용)|뭐\s*(했|나왔|논의|정했)|어떤\s*(얘기|내용|결정)|"
                        r"결정(된|한|된\s*것|한\s*것)\s*(거|것|사항|내용|뭐)|결정\s*사항|나온\s*(결정|얘기)|내용\s*(알려|정리|보여)|뭐\s*있었)")
MEETING_TAG_RE = re.compile(r"^\[(M\d+|E\d+R?)\]\s*")

FOLLOWUPS = {
    "SLAB3": ["그거 왜 바뀌었어?", "4층 슬래브 타설은 언제야?"],
    "SLAB4": ["3층 슬래브는 왜 연기됐어?", "레미콘은 어디 걸 써?"],
    "FACADE": ["왜 바뀌었어?", "저층부 화강석 샘플 승인은 누가 해?"],
    "CRANE": ["처음엔 왜 보류됐어?", "해체 업체 견적은 누가 맡았어?"],
    "CRANE_LOAD": ["인양 중량 제한은 왜 했어?", "우천 작업 기준이 뭐야?"],
    "FLOOR": ["보강 공사비는 누가 부담해?", "보류된 안건 뭐 있어?"],
    "NIGHT": ["야간 작업은 왜 금지됐어?", "우천 작업 기준이 뭐야?"],
}


def has_batchim(word: str) -> bool:
    ch = word.rstrip()[-1:]
    return bool(ch) and "가" <= ch <= "힣" and (ord(ch) - 0xAC00) % 28 != 0


def josa(word: str, a: str, b: str) -> str:
    """받침이 있으면 a(을·은·이), 없으면 b(를·는·가)."""
    return word + (a if has_batchim(word) else b)


def chunk_cite(n: int, c: Chunk, via: str, rerank: float | None = None) -> dict:
    m = c.meta
    return {"n": n, "chunk_id": c.chunk_id, "doc_id": c.doc_id, "title": c.title, "heading": c.heading, "text": c.text,
            "kind": c.kind, "meta": {k: v for k, v in m.items() if k not in ("cells", "parent")}, "items": c.items,
            "restricted": c.restricted, "policy": c.policy_label, "via": via, "rerank": rerank}


class RagService:
    def __init__(self, index: KnowledgeIndex, llm=None, store: ConversationStore | None = None,
                 cache: AnswerCache | None = None):
        self.index = index
        self.llm = llm or make_llm()
        self.fallback = MockLLM()
        self.store = store or ConversationStore()
        self.cache = cache or AnswerCache(redis_url="" if store is not None and store.backend == "memory" else None)

    # ---------------------------------------------------------------- 공통
    def _sources(self, chunks: list[Chunk]) -> list[str]:
        # 자막 묶음의 제목('00:01:20 · 주차장 램프 경사')은 색인이 붙인 요약이라 근거 문장처럼 쓰지 않는다 — 시각만 넘긴다
        return [f"{c.title} > {c.meta['start'] if c.kind == 'turns' else c.heading}: {c.context}" for c in chunks]

    def _finish(self, result: dict, lines: list[str], chunks: list[Chunk], via: str, head: str) -> None:
        answer = "\n".join([head, *lines])
        result["issues"] += verify_citations(answer, self._sources(chunks))
        answer, used = self._renumber(answer, chunks)
        result["answer"] = answer + "\n\n" + FOOTER
        result["citations"] = [chunk_cite(i, c, via) for i, c in enumerate(used, 1)]
        result["route"] = via

    @staticmethod
    def _renumber(answer: str, chunks: list) -> tuple[str, list]:
        used: list[int] = []
        for m in CITE_RE.finditer(answer):
            n = int(m.group(1))
            if n not in used and 1 <= n <= len(chunks):
                used.append(n)
        mapping = {old: new for new, old in enumerate(used, 1)}
        return CITE_RE.sub(lambda m: f"[{mapping.get(int(m.group(1)), m.group(1))}]", answer), [chunks[n - 1] for n in used]

    def _cite_builder(self):
        order: list[str] = []

        def cite(ids: list[str]) -> str:
            for i in ids:
                if i not in order:
                    order.append(i)
            return "".join(f"[{order.index(i) + 1}]" for i in ids)
        return order, cite

    def _step(self, result: dict, thought: str, action: str, observation: str = "") -> None:
        result["trace"]["steps"].append({"thought": thought, "action": action, "observation": observation})

    def _rule_chunk(self, p: Principal, section: str) -> Chunk | None:
        return next((c for c in self.index.chunks if c.doc_id == "RULES" and c.heading == section and c.visible_to(p)), None)

    def _refuse(self, result: dict, kind: str, matched: str, p: Principal) -> None:
        info = REFUSALS[kind]
        arts = [c for s in info["sections"] if (c := self._rule_chunk(p, s))]
        result.update(refused=True, refusal_type=kind, matched=matched, refusal_title=info["title"],
                      answer=f"{info['message']}\n{info['tip']}", route="policy",
                      citations=[chunk_cite(i, c, "policy") for i, c in enumerate(arts, 1)])
        if info["handoff"]:
            result["handoff"] = find_owner(self.index, p, info["handoff"])
        self._step(result, f"'{matched}' 표현은 {info['kind']}에 해당한다", "거부 정책 적용 — 검색하지 않음",
                   f"회의 운영 규정 '{', '.join(info['sections'])}' 인용")

    # ---------------------------------------------------------------- ① 조치 경로
    def _action_route(self, result: dict, q: str, p: Principal) -> bool:
        if not ACTION_RE.search(q):
            return False
        named = [n for n in self.index.people if n in q]
        owner = p.name if MY_RE.search(q) else (named[0] if named else None)
        overdue, soon = bool(OVERDUE_RE.search(q)), bool(SOON_RE.search(q)) and not OVERDUE_RE.search(q)
        if not (owner or overdue or soon):
            return False
        rows = actions(self.index, p, owner=owner, overdue=overdue, soon=soon)
        by_id = self.index.by_id()
        order, cite = self._cite_builder()
        who = "내" if owner == p.name else (f"{owner}님의" if owner else "현장")
        what = "지연된 조치" if overdue else ("7일 안에 마감인 조치" if soon else "조치 사항")
        self._step(result, f"{who} {josa(what, '을', '를')} 묻는다. 기한·지연은 대장 행으로 계산한다",
                   f"actions(owner={owner!r}, overdue={overdue}, soon={soon})", f"{len(rows)}건 (기준일 {settings.today})")
        result["actions"] = rows
        if not rows:
            result.update(route="action", answer=f"{who} {josa(what, '은', '는')} 열람 가능한 조치 대장에 없어요. (기준일 {settings.today:%Y-%m-%d})\n\n{FOOTER}")
            return True
        open_rows = [r for r in rows if r["status"] != "완료"]
        lines = [f"▸ {r['no']} {r['text']} — {r['owner']} · 기한 {r['due']} · {due_text(r)} {cite([r['chunk_id']])}"
                 for r in (open_rows if (owner and open_rows) else rows)[:8]]
        late = sum(r["overdue"] for r in rows)
        head = (f"{who} {josa(what, '을', '를')} 조치 대장에서 찾았어요. 기준일 {settings.today:%Y-%m-%d} · 진행 중 {len(open_rows)}건"
                + (f" · 지연 {late}건" if late else "") + ".")
        self._finish(result, lines, [by_id[i] for i in order], "action", head)
        return True

    # ---------------------------------------------------------------- ② 결정 이력
    def _lineage_route(self, result: dict, q: str, p: Principal) -> bool:
        subs = find_subjects(q)
        if not subs or not LINEAGE_RE.search(q):
            return False
        sid = subs[0]
        lin = self.index.lineage(sid, p)
        if not lin:
            return False
        name, by_id = subject_name(sid), self.index.by_id()
        order, cite = self._cite_builder()
        cur = lin[-1]
        changes = sum(r["status"] == "대체됨" for r in lin)
        self._step(result, f"'{name}' 안건의 결정을 묻는다. 같은 안건이 여러 회의에서 다시 정해졌을 수 있어 시간순으로 잇는다",
                   f"lineage(subject='{sid}')", f"기록 {len(lin)}건 · 변경 {changes}회 · 현재 {cur['status']}")
        when = lambda r: f"{r['date']} {r['meeting']}"  # noqa: E731
        spk = lambda r: f"{r['speaker']}: " if r["speaker"] else ""  # noqa: E731
        if cur["status"] == "보류(미결)":
            head = f"'{name}'{'은' if has_batchim(name) else '는'} 아직 결정되지 않고 보류 중이에요."
            lines = [f"▸ 현재 보류 — {spk(cur)}{cur['sentence']} ({when(cur)}) {cite([cur['chunk_id']])}"]
        else:
            head = (f"'{name}'의 지금 유효한 결정은 {cur['date']} {cur['meeting']}의 결정이에요."
                    + (f" 이 안건은 {changes}번 바뀌었어요." if changes else ""))
            lines = [f"▸ 현재 결정 — {spk(cur)}{cur['sentence']} ({when(cur)}) {cite([cur['chunk_id']])}"]
        if len(lin) > 1:
            for r in lin[:-1]:
                lines.append(f"▸ REV {r['rev']} {r['status']} — {r['sentence']} ({when(r)}) {cite([r['chunk_id']])}")
        if changes and WHY_RE.search(q):
            for i, r in enumerate(lin[:-1]):
                if r["status"] != "대체됨":
                    continue
                nxt = lin[i + 1]
                reason = next((c for c in nxt["context"] if not c.startswith(("결정:", "조치:"))), "") or nxt["sentence"]
                lines.append(f"▸ REV {r['rev']}→{nxt['rev']} 바뀐 이유 — {reason} {cite([nxt['chunk_id']])}")
        if changes and (rule := self._rule_chunk(p, "결정의 효력")):
            lines.append(f"▸ 회의 운영 규정: 같은 안건을 다시 결정하면 이전 결정은 효력을 잃습니다 {cite([rule.chunk_id])}")
        result["lineage"] = {"subject": sid, "name": name, "records": lin, "changes": changes}
        result["subject"] = sid
        result["meeting"] = cur["doc_id"]
        self._finish(result, lines, [by_id[i] for i in order], "lineage", head)
        return True

    def _pending_route(self, result: dict, q: str, p: Principal, f: MetaFilter) -> bool:
        if not PENDING_RE.search(q) or find_subjects(q) or not f.empty():
            return False
        rows = self.index.pending(p)
        by_id = self.index.by_id()
        order, cite = self._cite_builder()
        self._step(result, "아직 결정되지 않은 안건을 묻는다. 안건마다 마지막 기록이 보류인 것을 고른다", "pending()", f"{len(rows)}건")
        result["pending"] = rows
        if not rows:
            result.update(route="lineage", answer=f"열람 가능한 회의 기록에서 지금 보류 중인 안건은 없어요.\n\n{FOOTER}")
            return True
        lines = [f"▸ {r['subject_name']} — {r['sentence']} ({r['date']} {r['meeting']}) {cite([r['chunk_id']])}" for r in rows]
        self._finish(result, lines, [by_id[i] for i in order], "lineage", f"지금 보류 중인 안건은 {len(rows)}건이에요.")
        return True

    # ---------------------------------------------------------------- ③ 회의 요약
    def _summary_route(self, result: dict, q: str, p: Principal, f: MetaFilter, tagged: str | None) -> bool:
        if not (SUMMARY_RE.search(q) or (PENDING_RE.search(q) and (tagged or not f.empty()))):
            return False
        if tagged:
            ms = [d for d in self.index.meetings(p) if d.doc_id == tagged]
        elif not f.empty():
            ms = meetings_in(self.index, p, f)
        else:
            return False
        want = "보류" if PENDING_RE.search(q) else (f.item_type if f.item_type in ("결정", "보류") else None)
        by_id = self.index.by_id()
        order, cite = self._cite_builder()
        ids = {d.doc_id for d in ms}
        recs = [r for r in self.index.records if r.doc_id in ids and r.access.ok(p) and (want is None or r.kind == want)]
        acts = [] if want else actions(self.index, p, meetings=ids)
        self._step(result, "회의를 골라 결정·보류·조치를 모은다. 회의는 질문의 메타데이터 조건으로 고른다",
                   f"meetings_in({', '.join(f.chips()) or tagged})", f"회의 {len(ms)}건 · 기록 {len(recs)}건 · 조치 {len(acts)}건")
        result["summary"] = {"meetings": [d.public() for d in ms]}
        if not ms:
            return False
        lines = []
        for d in ms:
            mine = [r for r in recs if r.doc_id == d.doc_id]
            for r in mine:
                lines.append(f"▸ [{r.kind}] {subject_name(r.subject)} — {r.sentence} ({d.date} {d.title}) {cite([r.chunk_id])}")
            if not mine and not want:   # 결정이 없는 보고 회의는 첫 보고 내용을 보여 준다
                c = next((c for c in self.index.chunks if c.doc_id == d.doc_id and c.visible_to(p) and c.kind != "table_row"), None)
                if c:
                    first = c.text.splitlines()[0]
                    lines.append(f"▸ [보고] {first} ({d.date} {d.title}) {cite([c.chunk_id])}")
        for a in acts[:5]:
            lines.append(f"▸ [조치] {a['text']} — {a['owner']} · 기한 {a['due']} · {due_text(a)} {cite([a['chunk_id']])}")
        if not lines:
            result.update(route="summary", answer=f"고른 회의({', '.join(d.title for d in ms)})에 해당하는 기록이 없어요.\n\n{FOOTER}")
            return True
        names = ", ".join(f"{d.title}({d.date[5:]})" for d in ms[:4]) + (f" 외 {len(ms) - 4}건" if len(ms) > 4 else "")
        result["meeting"] = ms[-1].doc_id
        self._finish(result, lines, [by_id[i] for i in order], "summary", f"{names}에서 {want or '결정·보류·조치'} 사항을 모았어요.")
        return True

    # ---------------------------------------------------------------- ④ 검색 경로
    def _search_route(self, result: dict, q: str, p: Principal, f: MetaFilter) -> None:
        if (expanded := expand_query(q)) != q:
            self._step(result, "회의 기록에서 쓰는 표현으로 바꿔 찾는다", "동의어 확장", expanded)
            q = expanded
        found = search(self.index, q, p, k=settings.top_k, meta_filter=f)
        hits = [h for h in found["hits"] if h.rerank >= settings.min_evidence and h.chunk.doc_id != "GLOSSARY"]
        result["trace"].update(allowed_chunks=found["allowed"], scoped_chunks=found["scoped"], before_rerank=found["before_rerank"],
                               candidates=[h.to_dict() for h in found["candidates"]])
        self._step(result, "회의 내용을 묻는 질문이다. 내 열람 범위 안에서, 질문의 메타데이터 조건으로 좁혀 찾는다",
                   "search(권한 → 메타 필터 → BM25+벡터 → RRF → 리랭킹)",
                   f"열람 가능 {found['allowed']}청크 → 조건 {found['scoped']}청크 → 근거 {len(hits)}개")
        result["route"] = "search"
        if not hits:
            self._no_evidence(result, q, p, f if found["scoped"] == 0 and not f.empty() else None)
            return
        sources = self._sources([h.chunk for h in hits])
        try:
            answer = self.llm.answer(q, sources)
        except Exception as e:  # 외부 LLM 장애가 나도 서비스는 계속된다
            answer, result["issues"] = self.fallback.answer(q, sources), [f"LLM 오류: {safe_error(e)}"]
            result["model"] = f"{self.fallback.name} (LLM 장애로 대체)"
        issues = [] if is_not_found(answer) else verify_citations(answer, sources)
        if issues and self.llm is not self.fallback:
            result["issues"] += issues
            answer = self.fallback.answer(q, sources)
            result["model"] = f"{self.fallback.name} (인용 검증 실패로 대체)"
            issues = verify_citations(answer, sources)
        result["issues"] += issues
        if is_not_found(answer):
            self._no_evidence(result, q, p, None)
            return
        answer, used = self._renumber(answer, hits)
        result["answer"] = answer + "\n\n" + FOOTER
        result["citations"] = [chunk_cite(i, h.chunk, "search", round(h.rerank, 3)) for i, h in enumerate(used, 1)]
        result["meeting"] = used[0].chunk.meta.get("meeting_id") if used else None
        result["usage"] = estimate_usage(result["model"].split(" ")[0], build_prompt(q, sources), answer)

    def _no_evidence(self, result: dict, q: str, p: Principal, f: MetaFilter | None) -> None:
        owner = find_owner(self.index, p, q)
        answer = NO_EVIDENCE
        if f is not None:
            answer = (f"질문의 조건({', '.join(f.chips())})에 맞는 회의가 내 열람 범위에 없어요. "
                      "참석하지 않았거나 공유되지 않은 회의는 내용은 물론 열렸는지도 알려 드리지 않습니다.")
        if owner:
            answer += f"\n회의 기록 문의는 {owner['dept']} {owner['name']}(내선 {owner['ext']})에게 하세요. '{owner['task']}' 담당입니다."
            self._step(result, "근거가 없으니 지어내지 않고 문의처를 붙인다", "find_owner(question)", f"{owner['name']}")
        result.update(refused=True, refusal_type="no_evidence", answer=answer, handoff=owner)

    # ---------------------------------------------------------------- 진입점
    def ask(self, question: str, p: Principal, remember: bool = True, use_cache: bool = True) -> dict:
        t0 = time.perf_counter()
        history = self.store.get(p.username) if remember else []
        rewritten = rewrite_query(question.strip(), history)
        cached = self.cache.get(p.username, rewritten) if use_cache else None
        if cached:
            result = {**cached, "question": question, "cached": True}
        else:
            tag = MEETING_TAG_RE.match(rewritten)
            tagged = tag.group(1) if tag else None
            q = MEETING_TAG_RE.sub("", rewritten)
            f = parse_filter(q, self.index.people)
            sid = context_subject(q)
            result = {"question": question, "rewritten": rewritten if rewritten != question.strip() else None,
                      "refused": False, "refusal_type": None, "model": self.llm.name, "citations": [], "issues": [],
                      "route": None, "cached": False, "handoff": None, "subject": sid,
                      "subject_name": subject_name(sid) if sid else None, "filter": f.to_dict(), "meeting": tagged,
                      "followups": FOLLOWUPS.get(sid or "", [])[:2], "trace": {"steps": []}, "today": settings.today.isoformat()}
            if result["rewritten"]:
                self._step(result, "앞 대화를 이어 묻는 질문이다", "질문 보완(멀티턴)", rewritten)
            if f.chips():
                self._step(result, "질문에 기간·회의·발언자 조건이 있다", "자기질의 → 메타데이터 필터", " · ".join(f.chips()))
            if refusal := detect_refusal(q):
                self._refuse(result, *refusal, p)
            elif not (self._action_route(result, q, p) or self._lineage_route(result, q, p)
                      or (not tagged and self._pending_route(result, q, p, f)) or self._summary_route(result, q, p, f, tagged)):
                self._search_route(result, q, p, f)
            if use_cache and not result["issues"]:
                self.cache.put(p.username, rewritten, {k: v for k, v in result.items() if k not in ("question", "cached")})
        result["ms"] = round((time.perf_counter() - t0) * 1000, 1)
        if remember:
            self.store.add(p.username, {"question": question, "rewritten": result["rewritten"], "answer": result["answer"],
                                        "refused": result["refused"], "route": result.get("route"),
                                        "subject": result.get("subject"), "meeting": result.get("meeting")})
        return result


__all__ = ["RagService", "PRIME"]
