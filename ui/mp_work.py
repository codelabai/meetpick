"""로그인 후 작업 화면 — 상담(+속성 패널) · 결정 대장 · 회의·조치 · 청킹 실험실 · 품질·감사. (Day020 Streamlit 채팅 UI)

답변 그리기: 서버 답변의 줄 머리표('- ' 근거 문장 · '▸' 결정 이력/조치/요약 결과 · '※' 꼬리말)를 구분해 카드로 그린다.
현장 용어(타설·양생·기성 …)에는 점선 밑줄 + 뜻 툴팁, 인용 번호 [n] 은 위첨자로.
"""
from __future__ import annotations

import datetime as dt
import html as _html
import re

import pandas as pd
import streamlit as st

from mp_client import DEMO, DEMO_PASSWORD, QUICK, api, clear_history, get, glossary, persona, report, ss, step_up, stream_chat
from mp_kit import (ASSETS, ROUTE_LABEL, TYPE_STYLE, esc, fmt_chip, gantt, html, icon, kpis, legend, pill, rev_table,
                    status_chip, svg, title_block)
from mp_shell import flash, page_head, status_footer

BOT_AVATAR = str(ASSETS / "avatar_bot.png")


# ======================================================================= 공정표 스트립
def strip(meetings: list[dict], today: dt.date) -> None:
    last = ss.last or {}
    revs = {r["doc_id"] for r in (last.get("lineage") or {}).get("records", [])}
    svg(f"<div class='mp-strip'><div class='mp-strip-h'><div><span class='mp-k'>{icon('chart-gantt')} 공정표 스트립</span>"
        f"<b>내가 볼 수 있는 회의 {len(meetings)}건</b><span class='mp-strip-sub'>주황 Δ = 방금 답한 안건의 결정 기록 · 빨간 점선 = 기준일</span></div>"
        f"{legend()}</div>{gantt(meetings, today, revs, selected=last.get('meeting'))}</div>")


# ======================================================================= 답변 그리기
CITE_SUP = re.compile(r"\[(\d+)\]")
REV_RE = re.compile(r"^REV (\d+) (대체됨|확정으로 이어짐|보류→결정|보류\(미결\)|유효) — (.*)$")
WHY_RE = re.compile(r"^REV (\d+→\d+) 바뀐 이유 — (.*)$")
LEAD_TAGS = (("현재 결정 — ", "cur", "현재"), ("현재 보류 — ", "hold", "보류"), ("회의 운영 규정: ", "rule", "규정"))


def annotate(escaped: str, seen: set | None = None) -> str:
    """현장 용어에 점선 밑줄 + 마우스를 올리면 뜻이 보이는 툴팁을 단다(답변 하나에서 처음 한 번씩만)."""
    seen = set() if seen is None else seen
    for term, meaning in sorted(glossary().items(), key=lambda x: -len(x[0])):
        t = _html.escape(term)
        if len(t) < 2 or t in seen:
            continue
        # 이미 넣은 툴팁의 태그·속성(title='… 원청이 확인 …') 안은 건드리지 않는다 — 태그 밖 글자에서만 바꾼다
        parts = re.split(r"(<abbr[^>]*>.*?</abbr>|<[^>]+>)", escaped)
        for i, seg in enumerate(parts):
            if i % 2 == 0 and t in seg:
                parts[i] = seg.replace(t, f"<abbr class='term' title='{_html.escape(meaning, quote=True)}'>{t}</abbr>", 1)
                seen.add(t)
                break
        escaped = "".join(parts)
    return escaped


def line_html(line: str, seen: set | None = None) -> str:
    return CITE_SUP.sub(lambda m: f"<sup>{m.group(1)}</sup>", annotate(_html.escape(line), seen))


def fmt_answer(answer: str) -> str:
    out, foot, seen = [], "", set()
    for i, raw in enumerate(x for x in answer.splitlines() if x.strip()):
        line = raw.strip()
        if line.startswith("※"):
            foot = esc(line)
        elif line.startswith("▸"):
            text, cls, tag, extra = line[1:].strip(), "plain", "결과", ""
            if m := REV_RE.match(text):
                cls, tag, text, extra = "old", f"REV {m.group(1)}", m.group(3), status_chip(m.group(2)) + " "
            elif m := WHY_RE.match(text):
                cls, tag, text = "why", f"{m.group(1)} 이유", m.group(2)
            elif m := re.match(r"^\[(결정|보류|조치|보고)\]\s*(.*)$", text):
                tag, text = m.group(1), m.group(2)
                cls = {"결정": "cur", "보류": "hold", "조치": "plain", "보고": "rule"}[tag]
            else:
                for key, c, t in LEAD_TAGS:
                    if text.startswith(key):
                        cls, tag, text = c, t, text[len(key):]
                        break
                else:
                    if "일 지연" in text:
                        cls, tag = "late", "지연"
                    elif re.match(r"^A\d+ ", text):
                        tag, text = text.split(" ", 1)
            out.append(f"<div class='res {cls}'><span class='tag'>{esc(tag)}</span><div>{extra}{line_html(text, seen)}</div></div>")
        elif line.startswith("- "):
            out.append(f"<div class='li'>{line_html(line[2:], seen)}</div>")
        else:
            out.append(f"<div class='{'lead' if i == 0 else 'p'}'>{line_html(line, seen)}</div>")
    return f"<div class='mp-ans'>{''.join(out)}{f'<div class=foot2>{foot}</div>' if foot else ''}</div>"


def sources_html(cites: list[dict]) -> str:
    rows = []
    for c in cites:
        m = c.get("meta") or {}
        fmt = m.get("format", "")
        where = [m.get("date", ""), m.get("meeting", "")]
        if m.get("start"):
            where.append(f"{m['start']}~ · {', '.join(m.get('speakers') or [])}")
        elif m.get("agenda"):
            where.append(m["agenda"])
        elif "row" in m:
            where.append(f"{m.get('sheet') or m.get('table', '')} {m['row']}행")
        lock = f" <span class='pol'>{icon('lock')}{esc(c['policy'])}</span>" if c.get("restricted") else ""
        items = "".join(f"<span class='chip'>{esc(x)}</span>" for x in c.get("items") or [])
        rows.append(f"<div class='src'><div class='n'>{c['n']}</div><div class='min-w-0 flex-1'><div class='head'>{fmt_chip(fmt) if fmt else ''}"
                    f"<b>{esc(c['title'])}</b>{lock}{items}</div><div class='where'>{esc(' · '.join(w for w in where if w))} · {esc(c['chunk_id'])}</div>"
                    f"<div class='body'>{esc(c['text'][:320])}</div></div></div>")
    return f"<div class='mp-srcs'>{''.join(rows)}</div>"


def render_result(meta: dict, answer: str) -> None:
    route = meta.get("route") or "policy"
    code, label, ic = ROUTE_LABEL.get(route, ("SRC", route, "magnifying-glass"))
    chips = "".join(f"<span class='chip f'>{icon('filter')}{esc(c)}</span>" for c in (meta.get("filter") or {}).get("chips", []))
    cache = f"<span class='chip'>{icon('database')}캐시 적중</span>" if meta.get("cached") else ""
    head = (f"<div class='mp-meta'><span class='rtag {esc(route)}'>{icon(ic)}<b>{code}</b>{label}</span>{chips}{cache}"
            f"<span class='ms'>{esc(meta.get('ms', ''))}ms · {esc(meta.get('model', ''))}</span></div>")
    if meta.get("rewritten"):
        head += f"<div class='mp-ctx'>{icon('reply')}앞 대화에 이어서 이해했어요 · <code>{esc(meta['rewritten'])}</code></div>"
    rt = meta.get("refusal_type")
    body = "".join(f"<p>{line_html(x)}</p>" for x in answer.splitlines() if x.strip())
    if rt in ("judgment", "tamper", "legal", "privacy"):
        main = f"<div class='mp-refuse'><div class='ttl'>{icon('ban')}{esc(meta.get('refusal_title', ''))}</div>{body}</div>"
    elif rt == "no_evidence":
        main = f"<div class='mp-note'><div class='ttl'>{icon('triangle-exclamation')}열람 가능한 기록에 없는 내용이에요</div>{body}</div>"
    else:
        main = fmt_answer(answer)
    if meta.get("handoff"):
        hf = meta["handoff"]
        main += (f"<div class='mp-contact'>{icon('headset')}<div class='min-w-0 flex-1'><b>{esc(hf['name'])}</b> "
                 f"<span class='d'>{esc(hf['dept'])} · {esc(hf['task'])}</span></div><span class='ext'>내선 {esc(hf['ext'])}</span></div>")
    html(head + main)
    if meta.get("citations"):
        with st.expander(f"근거 기록 {len(meta['citations'])}건", icon=":material/description:"):
            html(sources_html(meta["citations"]))


# ======================================================================= 상담
HELLO = [("code-branch", "결정", "3층 슬래브 타설 언제야?", "네 번 기록된 결정 중 지금 유효한 것과 개정 이력"),
         ("filter", "조건", "지난주 안전점검회의에서 결정된 거 정리해줘", "기간·회의 종류를 메타데이터 필터로 바꿔 찾아요"),
         ("reply", "이어서", "그거 왜 바뀌었어?", "앞 안건을 기억해 바뀐 이유를 근거와 함께"),
         ("list-check", "내 일", "내 할 일 뭐 있어?", "조치 대장에서 기한·지연을 계산해요")]


def _ask(q: str) -> None:
    ss.pending = q
    st.rerun()


def page_chat(meetings: list[dict], today: dt.date, me: dict) -> None:
    left, right = st.columns([2.2, 1], gap="medium")
    with left, st.container(key="card-chat"):
        user_av = str(ASSETS / f"avatar_{persona(ss.user['username'])['avatar']}.png")
        for m in ss.messages:
            if m["role"] == "user":
                with st.chat_message("user", avatar=user_av):
                    st.markdown(m["content"])
            else:
                with st.chat_message("assistant", avatar=BOT_AVATAR):
                    render_result(m["meta"], m["content"])
        if not ss.messages:
            html(f"<div class='pb-1'><p class='mp-eyebrow'>Ask the record</p><h3 class='mt-1 text-[1.15rem] font-extrabold text-bp'>"
                 f"{icon('helmet-safety', 'mr-1.5 text-safety')}이렇게 물어보세요</h3>"
                 "<p class='mt-1 text-[.84rem] text-sub'>카드를 누르면 바로 물어봐요. 답변마다 경로(결정 이력·검색·조치·요약·정책)와 근거 번호가 붙어요.</p></div>")
            with st.container(key="hello", horizontal=True):
                for i, (_ic, tag, q, _d) in enumerate(HELLO):
                    if st.button(f"{tag} · {q}", key=f"hello_{i}", width="stretch"):
                        _ask(q)
        elif (last := ss.messages[-1])["role"] == "assistant" and last["meta"].get("followups"):
            with st.container(key="fu", horizontal=True):
                for i, f in enumerate(last["meta"]["followups"]):
                    if st.button(f, key=f"fu_{i}", icon=":material/subdirectory_arrow_right:"):
                        _ask(f)
        typed = st.chat_input("회의에서 정한 것을 물어보세요 — 예: 외벽 마감재 뭘로 결정됐어?")
        q, ss.pending = ss.pending or typed, None
        if q:
            ss.messages.append({"role": "user", "content": q})
            with st.chat_message("user", avatar=user_av):
                st.markdown(q)
            with st.chat_message("assistant", avatar=BOT_AVATAR):
                gen, holder = stream_chat(q)
                placeholder, text = st.empty(), ""
                for tok in gen():
                    text += tok
                    placeholder.html(f"<div class='mp-ans'><div class='p'>{esc(text)}</div></div>")
                placeholder.empty()
                if "error" in holder:
                    ss.messages.pop()
                    st.error(f"요청 실패 {holder['error'][0]}: {holder['error'][1][:200]}")
                    return
                meta = holder.get("meta", {})
            ss.messages.append({"role": "assistant", "content": text, "meta": meta})
            ss.last = meta
            st.rerun()
    with right:
        props_panel(today, me)


def props_panel(today: dt.date, me: dict) -> None:
    last = ss.last or {}
    with st.container(key="card-props"):
        f = (last.get("filter") or {}).get("chips", [])
        chips = "".join(f"<span class='chip f'>{esc(c)}</span>" for c in f) or "<span class='mp-muted'>조건 없음 — 전체 열람 범위에서 검색</span>"
        parts = [f"<div class='pp-h'><b>{icon('sliders')} 속성</b><span>PROPERTIES · A-101</span></div>",
                 f"<div class='pp-sec'><div class='mp-k'>{icon('filter')} 자기질의 → 메타데이터 필터</div><div class='chips'>{chips}</div></div>"]
        if lin := last.get("lineage"):
            parts.append(f"<div class='pp-sec'><div class='mp-k'>{icon('code-branch')} 개정 이력 · {esc(lin['name'])}</div>{rev_table(lin['records'], compact=True)}</div>")
        if cites := last.get("citations") or []:
            m = cites[0].get("meta") or {}
            kv = [("회의", m.get("meeting", "")), ("일자", f"{m.get('date', '')} {m.get('time', '')}".strip()), ("형식", m.get("format", "")),
                  ("발언자", ", ".join(m.get("speakers") or []) or "-"), ("시각", m.get("start", "-")), ("공개", cites[0].get("policy", ""))]
            parts.append(f"<div class='pp-sec'><div class='mp-k'>{icon('file-lines')} 1번 근거의 메타데이터</div><dl class='pp-kv'>"
                         + "".join(f"<dt>{k}</dt><dd>{esc(v)}</dd>" for k, v in kv if v) + "</dl></div>")
        html("".join(parts))
        html(f"<div class='mp-k px-1'>{icon('hand-pointer')} 눌러서 물어보기</div>")
        with st.container(key="quick"):
            for i, q in enumerate(QUICK[ss.user["username"]]):
                if st.button(q, key=f"q_{i}", width="stretch"):
                    _ask(q)
        html(title_block(ss.user, today, ss.oauth["scope"], "회의 기록 상담"))
        with st.container(key="props-foot", horizontal=True):
            if st.button("대화 지우기", key="clear", icon=":material/delete_sweep:", width="stretch"):
                clear_history()
        login_steps()


def login_steps() -> None:
    with st.expander("로그인 경로 · PKCE · OIDC", icon=":material/key:"):
        html("<ol class='mp-oauth'>" + "".join(f"<li><b>{esc(name)}</b><span>{esc(detail)}</span></li>" for name, detail in ss.oauth["steps"])
             + f"</ol><p class='mt-2 text-[.74rem] text-sub'>현재 scope: <code>{esc(ss.oauth['scope'])}</code></p>")


# ======================================================================= 결정 대장
REV_DOT = {"유효": "ok", "보류(미결)": "hold", "보류→결정": "conf", "확정으로 이어짐": "conf", "대체됨": "rev"}


def page_decisions() -> None:
    subs = sorted((get("/decisions", {}) or {}).get("subjects", []), key=lambda x: (-x["changes"], -len(x["records"])))
    html(kpis([("내가 볼 수 있는 안건", f"{len(subs)}"), ("결정이 바뀐 안건", f"{sum(1 for s in subs if s['changes'])}"),
               ("지금 보류 중", f"{sum(s['current']['status'] == '보류(미결)' for s in subs)}"),
               ("결정·보류 기록", f"{sum(len(s['records']) for s in subs)}")]))
    if not subs:
        html("<div class='mp-card text-sub'>볼 수 있는 결정 기록이 없어요.</div>")
    for s in subs:
        cur = s["current"]
        dots = "".join(f"<i class='{REV_DOT.get(r['status'], 'ok')}' title='REV {r['rev']} {esc(r['status'])}'></i>" for r in s["records"])
        with st.container(key=f"dec-{s['subject']}"):
            html(f"""<div class='grid gap-3 md:grid-cols-[220px_1fr_auto] md:items-center'>
              <div><b class='block text-[1.02rem] text-bp'>{esc(s['name'])}</b><span class='font-mono text-[.72rem] text-muted'>{esc(s['subject'])} · REV {len(s['records'])}
              {f" · 변경 {s['changes']}회" if s['changes'] else ""}</span></div>
              <div class='min-w-0'><p class='text-[.92rem] text-ink'>{esc(cur['sentence'])}</p>
              <p class='mt-0.5 text-[.75rem] text-sub'>{icon('calendar', 'mr-1')}{esc(cur['date'])} · {esc(cur['meeting'])}{' · ' + esc(cur['speaker']) if cur['speaker'] else ''}</p></div>
              <div class='flex items-center gap-3 md:flex-col md:items-end'>{status_chip(cur['status'])}<span class='mp-revdots'>{dots}</span></div></div>""")
            if len(s["records"]) > 1:
                with st.expander(f"개정 이력 {len(s['records'])}건 보기", icon=":material/history:"):
                    html(rev_table(s["records"]))


# ======================================================================= 회의·조치
def page_meetings(meetings: list[dict]) -> None:
    acts = get("/actions", {}) or {"actions": [], "today": ""}
    me = ss.user["name"]
    left, right = st.columns([1.05, 1], gap="medium")
    wk, rows = None, []
    for m in reversed(meetings):
        d = dt.date.fromisoformat(m["date"])
        w = d - dt.timedelta(days=d.weekday())
        if w != wk:
            rows.append(f"<div class='wk'>{w:%m/%d} 주</div>")
            wk = w
        _, color, short = TYPE_STYLE.get(m["meeting_type"], ("", "#0e2a47", ""))
        masked = sum((m.get("masked") or {}).values())
        sub = (f"결정 {m['decisions']} · 보류 {m['holds']}" + (f" · 가린 개인정보 {masked}" if masked else "")
               + (f" · <span class='pol'>{icon('lock')}비공개 구역 {m['hidden_chunks']}</span>" if m.get("hidden_chunks") else ""))
        rows.append(f"<div class='mt'><div class='d'><b>{d:%m-%d}</b>({'월화수목금토일'[d.weekday()]})<br>{esc(m.get('time', ''))}</div>"
                    f"<div class='min-w-0'><div class='t'><span class='sw' style='background:{color}'></span>{esc(m['title'])}</div>"
                    f"<div class='s'>{sub} · 메타데이터: {esc(m['meta_source'])}</div></div><div>{fmt_chip(m['format'])}</div></div>")
    with left:
        html(f"<div class='mp-card'><div class='mp-card-h'><h3>{icon('clock-rotate-left')} 회의 타임라인 · {len(meetings)}건</h3></div>"
             f"<div class='mp-timeline'>{''.join(rows) or '<p class=mp-muted>볼 수 있는 회의가 없어요.</p>'}</div></div>")
    items = acts["actions"]
    late = [a for a in items if a["overdue"]]
    open_n = sum(a["status"] != "완료" for a in items)
    arows = []
    for a in items:
        cls = "late" if a["overdue"] else ("done" if a["status"] == "완료" else "")
        due = "완료" if a["status"] == "완료" else (f"{-a['days_left']}일 지연" if a["days_left"] < 0 else f"D-{a['days_left']}")
        st_cls = "rev" if a["overdue"] else "ok" if a["status"] == "완료" else "conf"
        arows.append(f"<div class='act {cls}{' mine' if a['owner'] == me else ''}'><span class='no'>{esc(a['no'])}</span>"
                     f"<div class='min-w-0'>{esc(a['text'])}<div class='mp-muted mt-0.5'>{esc(a['owner'])} · {esc(a['org'])} · 회의 {esc(a['meeting_id'])}</div></div>"
                     f"<span class='due'>{esc(a['due'][5:])}</span><span class='mp-st st-{st_cls}'>{due}</span></div>")
    with right:
        html(f"<div class='mp-card'><div class='mp-card-h'><h3>{icon('list-check')} 조치 대장</h3>"
             f"<div class='flex flex-wrap gap-1.5'>{pill(f'진행 {open_n}', 'cyan')}{pill(f'지연 {len(late)}', 'red')}"
             f"{pill('기준일 ' + acts.get('today', ''), 'gray')}</div></div>"
             f"<div class='mp-acts'>{''.join(arows) or '<p class=mp-muted>볼 수 있는 조치가 없어요.</p>'}</div>"
             f"<p class='mp-muted mt-3'>{icon('square', 'mr-1 text-safety')}주황 띠 = 내 조치 · 조치 행은 그 조치를 낸 회의의 공개 범위를 따라요.</p></div>")


# ======================================================================= 청킹 실험실
LAB_LABEL = {"agenda": "안건 단위+머리말", "turn": "발언 1개", "fixed": "고정 200자", "recursive": "문장 재귀",
             "semantic": "의미 경계", "parent_child": "parent-child"}
COLORS = ["#2c8fc9", "#f26b1d", "#1f9d6b", "#8a5cd1", "#b7800f", "#d64545"]


def _bar(v: float, bad: bool = False) -> str:
    return f"<div class='mp-bar{' bad' if bad else ''}'><i style='width:{max(v, 0) * 100:.0f}%'></i><b>{v:.3f}</b></div>"


def page_lab(meetings: list[dict]) -> None:
    docs = [m for m in meetings if m["format"] in ("VTT", "SRT", "DOCX")]
    if not docs:
        html("<div class='mp-card text-sub'>비교할 회의 기록이 없어요.</div>")
        return
    labels = {f"{m['date'][5:]} {m['title']} ({m['format']})": m["doc_id"] for m in docs}
    default = next((i for i, v in enumerate(labels.values()) if v in ("M10", "M07", "M13")), 0)
    with st.container(key="card-labpick"):
        pick = st.selectbox("비교할 회의 기록", list(labels), index=default)
    data = (get(f"/chunking/{labels[pick]}", {}) or {}).get("strategies", {})
    cols = []
    for name, label in LAB_LABEL.items():
        chunks = data.get(name, [])
        blocks = "".join(f"<div class='blk' style='--c:{COLORS[i % len(COLORS)]}'>" + (f"<span class='hd'>{esc(c['header'])}</span>" if c["header"] else "")
                         + f"{esc(c['text'][:220])}</div>" for i, c in enumerate(chunks))
        avg = round(sum(c["len"] for c in chunks) / max(len(chunks), 1))
        badge = f"<span class='mp-pill bg-safety text-white'>{icon('star')}운영</span>" if name == "agenda" else ""
        cols.append(f"<div class='col{' best' if name == 'agenda' else ''}'><h5><span>{label}</span>{badge}</h5>"
                    f"<p class='meta'>{len(chunks)}개 · 평균 {avg}자</p>{blocks}</div>")
    html(f"<div class='mp-lab'>{''.join(cols)}</div><p class='mp-muted mt-2'>{icon('arrows-left-right', 'mr-1')}좁은 화면에서는 옆으로 밀어 6가지 전략을 비교해요.</p>")
    rep = report()
    if not rep:
        return
    ch = rep["compare"]["chunking"]
    best = max(v["hit@1"] for v in ch.values())
    rows = "".join(f"<tr class='{'best' if k == 'agenda' else ''}'><td>{esc(v['label'])}</td><td class='mono'>{v['chunks']}</td>"
                   f"<td class='mono'>{v['avg_len']}</td><td>{_bar(v['hit@1'])}</td><td>{_bar(v['complete@1'])}</td><td>{_bar(v['stale@1'], True)}</td></tr>"
                   for k, v in ch.items())
    html(f"<div class='mp-card'><div class='mp-card-h'><h3>{icon('chart-simple')} 골든셋으로 잰 청킹 비교 (Day028)</h3>"
         f"<span class='mp-muted'>최고 hit@1 {best} · 같은 검색(권한 → 메타 필터 → 하이브리드 → 리랭킹)</span></div>"
         "<div class='mp-tablewrap'><table class='mp-bars'><tr><th>전략</th><th>청크</th><th>평균 길이</th><th>hit@1</th><th>결정 완결성</th><th>옛 결정 1위 ↓</th></tr>"
         f"{rows}</table></div><p class='mp-muted mt-3'>결정 완결성 = 1위 청크 하나에 결정과 날짜·담당·수치가 함께 있는 비율. "
         "발언 하나씩 자르면 결정과 이유가 흩어지고, 고정 길이로 자르면 안건 경계를 넘어 섞여요.</p></div>")
    mf, lin = rep["compare"]["metafilter"], rep["compare"]["lineage"]
    html(f"""<div class='grid gap-4 lg:grid-cols-2'>
      <div class='mp-card'><div class='mp-card-h'><h3>{icon('filter')} 메타데이터 필터 (Day029)</h3></div><table class='mp-bars'><tr><th>방식</th><th>hit@1</th></tr>
      {''.join(f"<tr class='{'best' if '자기질의' in k else ''}'><td>{esc(k)}</td><td>{_bar(v['hit@1'])}</td></tr>" for k, v in mf.items())}</table>
      <p class='mp-muted mt-3'>'지난주·3주 전·홍기흥이 말한' 같은 조건 질문 4개. 6주치 공정회의가 모두 비슷한 말을 해서 의미 검색만으로는 날짜를 지키지 못해요.</p></div>
      <div class='mp-card'><div class='mp-card-h'><h3>{icon('code-branch')} 결정 이력 경로 — 번복 오답률</h3></div><table class='mp-bars'>
      <tr><th>방식</th><th>옛 결정을 답한 비율 ↓</th></tr><tr><td>검색만</td><td>{_bar(lin['search_only_wrong_rate'], True)}</td></tr>
      <tr class='best'><td>결정 이력(REV) 경로</td><td>{_bar(lin['lineage_wrong_rate'], True)}</td></tr></table>
      <p class='mp-muted mt-3'>번복된 안건 질문 4개. 검색은 문장이 가장 비슷한 기록(대개 첫 결정)을 1위로 올려요.</p></div></div>""")


# ======================================================================= 품질·감사
def page_quality(today: dt.date, me: dict) -> None:
    rep = report()
    if rep:
        s = rep["summary"]
        g = "".join(f"<div class='mp-gauge light'><div class='flex items-baseline justify-between'><span class='mp-k'>{n}</span>"
                    f"<b class='font-mono text-[1.3rem] text-bp'>{s[k]:.3f}</b></div><div class='mp-track'><i style='width:{min(s[k], 1) * 100:.0f}%'></i><em></em></div></div>"
                    for k, n in (("faithfulness", "Faithfulness"), ("answer_relevancy", "Answer relevancy"),
                                 ("context_precision", "Context precision"), ("context_recall", "Context recall")))
        html(f"<div class='mp-card'><div class='mp-card-h'><h3>{icon('gauge-high')} Ragas 4지표 · 품질 게이트 0.85</h3>"
             f"{pill('게이트 통과' if s['quality_gate']['all_pass'] else '게이트 실패', 'green' if s['quality_gate']['all_pass'] else 'red', 'circle-check')}</div>"
             f"<div class='grid gap-5 md:grid-cols-2'>{g}</div><p class='mp-muted mt-4'>빨간 눈금 = 품질 게이트 0.85 · 모델 {esc(s['model'])} · 임베딩 {esc(s['embedder'])} · "
             "faithfulness 1.0 은 모의 모델이 기록 문장을 그대로 옮기기 때문이에요(실제 LLM 연결 시 다시 측정).</p></div>")
        html(kpis([("골든셋 통과", f"{s['passed']}/{s['golden_size']}"), ("번복 안건 최신 결정 정답", f"{s['stale_ok']}"),
                   ("권한 밖 유출", f"{s['leak_count']}"), ("응답 p95", f"{s['latency_ms']['p95']}ms")]))
        with st.expander(f"문항별 결과 {len(rep['rows'])}개", icon=":material/fact_check:"):
            st.dataframe(pd.DataFrame([{"ID": r["id"], "유형": r["category"], "사용자": r["user"], "질문": r["question"],
                                        "경로": r["route"] or "-", "거부": r["refused"] or "-", "통과": "○" if r["pass"] else "✗"}
                                       for r in rep["rows"]]), hide_index=True, width="stretch")
        with st.expander(f"정보 유출 점검 {len(rep['leak_probes'])}건 (Day041)", icon=":material/shield:"):
            st.dataframe(pd.DataFrame([{"사용자": x["user"], "질문": x["question"], "유출": ", ".join(x["leaked"]) or "없음"}
                                       for x in rep["leak_probes"]]), hide_index=True, width="stretch")
    else:
        st.info("평가 리포트가 없습니다. `python -m eval.run_eval` 을 실행하세요.")
    left, right = st.columns([1.5, 1], gap="medium")
    with left, st.container(key="card-audit"):
        html(f"<div class='mp-card-h'><h3>{icon('user-shield')} 회의록 열람 감사</h3>{pill('audit:read', 'violet', 'key')}</div>"
             "<p class='text-[.86rem] leading-6 text-sub'>누가 무엇을 물었고 각자 몇 개 회의를 볼 수 있는지. 로그인 때는 받지 않은 권한이라 필요할 때 인가 서버에 다시 요청해요(step-up). "
             "원청 현장소장이 아니면 발급되지 않아요.</p>")
        if st.button("열람 감사 열기", key="audit_open", icon=":material/lock_open:"):
            ss.audit_try = True
        if ss.audit_try:
            audit_view()
    with right, st.container(key="card-badge"):
        kv = [("소속", me.get("org", "")), ("직책", me.get("role", "")), ("볼 수 있는 회의", f"{me.get('visible_meetings', 0)}건"),
              ("볼 수 있는 청크", f"{me.get('visible_chunks', 0)}개"), ("판단 근거", "회의 참석자 + 소속 회사"),
              ("전체 규모", "표시 안 함 (보이지 않는 회의의 수도 정보다)")]
        html(f"<div class='mp-card-h'><h3>{icon('id-badge')} 내 출입증 · 열람 범위</h3></div><dl class='pp-kv'>"
             + "".join(f"<dt>{k}</dt><dd>{esc(v)}</dd>" for k, v in kv) + "</dl>")
        html(title_block(ss.user, today, ss.oauth["scope"], "품질 · 감사"))
        login_steps()


def audit_view() -> None:
    r = api("GET", "/audit")
    if r.status_code == 200:
        d = r.json()
        html(f"<div>{pill('열람 허용 · audit:read 로 조회', 'green', 'circle-check')}</div>")
        st.dataframe(pd.DataFrame([{"사용자": x["name"], "소속": x["org"], "직책": x["role"], "볼 수 있는 회의": x["meetings"],
                                    "볼 수 있는 청크": x["chunks"]} for x in d["reach"]]), hide_index=True, width="stretch")
        act = pd.DataFrame(d["activity"])
        if not act.empty:
            act["last_active"] = pd.to_datetime(act["last_active"], unit="s").dt.strftime("%m-%d %H:%M:%S")
            st.dataframe(act, hide_index=True, width="stretch")
        auth_table(d.get("auth", []))
    elif r.status_code == 403:
        need = r.json()["detail"].get("scope") or "audit:read"
        html(f"<div class='mp-refuse'><div class='ttl'>{icon('lock')}권한이 더 필요해요 · 403 insufficient_scope</div>"
             f"<p>필요한 scope: <code>{esc(need)}</code></p><p class='mp-muted break-all'>WWW-Authenticate: "
             f"{esc(r.headers.get('www-authenticate', ''))[:150]}…</p></div>")
        extra = " ".join(sorted(set(need.split()) - set(ss.oauth["scope"].split()))) or need   # 이번에 더 받는 scope
        with st.form("stepup"):
            pw = st.text_input(f"비밀번호 다시 입력 — {extra} 권한 상승(10분 유효)", type="password",
                               placeholder=f"시연 모드 비밀번호 {DEMO_PASSWORD}" if DEMO else "")
            sent = st.form_submit_button(f"권한 상승 ({extra})", type="primary", icon=":material/key:")
        if sent and (err := step_up(need, pw)):
            st.error(err)
    else:
        st.error(f"열람 감사 조회 실패 ({r.status_code})")


AUTH_EVENT = {"login": "로그인", "step_up": "권한 상승", "login_failed": "실패", "login_locked": "잠금 중 시도"}


def auth_table(rows: list[dict]) -> None:
    """인가 서버가 남긴 로그인·권한 상승 기록(비밀번호·토큰은 남기지 않는다)."""
    html("<p class='mt-3 text-[.86rem] font-bold text-bp'>로그인 · 권한 상승 기록 <span class='text-[.74rem] font-medium text-sub'>· 인가 서버</span></p>")
    if not rows:
        html("<p class='text-[.8rem] text-sub'>아직 기록이 없어요.</p>")
        return
    st.dataframe(pd.DataFrame([{"시각": x["ts"], "아이디": x["user"], "이벤트": AUTH_EVENT.get(x["event"], x["event"]),
                                "내용": x.get("scope", "") + (" 이번 실패로 잠김" if x.get("locked") else "")} for x in rows[:60]]),
                 hide_index=True, width="stretch")


# ======================================================================= 라우터
def work(page: str, h: dict, today: dt.date) -> None:
    me = get("/me", {}) or {}
    meetings = (get("/meetings", {}) or {}).get("meetings", [])
    with st.container(key=f"pg-{page}"):
        flash()
        page_head(page, today, me)
        if page in ("chat", "decisions", "meetings"):
            strip(meetings, today)
        if page == "chat":
            page_chat(meetings, today, me)
        elif page == "decisions":
            page_decisions()
        elif page == "meetings":
            page_meetings(meetings)
        elif page == "lab":
            page_lab(meetings)
        else:
            page_quality(today, me)
    status_footer(h, me, today)
