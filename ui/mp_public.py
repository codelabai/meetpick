"""공개 화면 — 랜딩(서비스 소개) · 현장 출입(로그인).

랜딩 구성: 히어로(현장 사진 + 개정 이력 카드) → 안전 테이프 띠 → 왜 필요한가(번복·조건·권한) → 같은 질문, 다른 출입증
→ RAG 파이프라인 6단계 → 검증 결과(eval/report.json 실측값) → 지원 형식 8종 → AI가 하지 않는 말 → CTA → 푸터.
"""
from __future__ import annotations

import json
from pathlib import Path

import streamlit as st

from mp_client import DEMO, DEMO_PASSWORD, LOCK_HINT, PERSONAS, go, health, login as do_login, ss, today_of
from mp_kit import IMG, ORG_TONE, avatar_img, esc, fmt_chip, html, icon, kdate, pill, unsplash
from mp_shell import footer

ROOT = Path(__file__).resolve().parent.parent


def _report_file() -> dict:
    """랜딩의 수치는 저장소에 커밋된 평가 리포트(eval/report.json)에서 읽는다 — 로그인 전이라 API 를 부를 수 없다."""
    try:
        return json.loads((ROOT / "eval" / "report.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


# ---------------------------------------------------------------- 랜딩
REV_STORY = [  # 3층 슬래브 타설(SLAB3) — 6주 사이 네 번 기록된 실제 시연 데이터의 흐름
    ("1", "첫 결정", "3층 슬래브 타설일을 정한다", "제1차 주간 공정회의", "rev"),
    ("2", "우천 연기", "우천 예보로 이틀 미룬다", "제3차 주간 공정회의", "rev"),
    ("3", "재변경", "레미콘 공장 고장 → 대체 공급처로 다시 바꾼다", "[긴급] 일정 재변경 통보 · 메일", "conf"),
    ("4", "최종 확정", "07시 타설 시작으로 최종 확정", "제4차 주간 공정회의 · 홍기흥", "ok"),
]


def _hero_card() -> str:
    rows = "".join(f'''<li class="mp-rev-row {cls}"><span class="mp-tri">{n}</span><div class="min-w-0 flex-1">
        <div class="flex flex-wrap items-center gap-2"><b class="text-[.92rem] text-bp">{esc(tag)}</b>
        {'<span class="mp-st st-ok">현재 유효</span>' if cls == "ok" else '<span class="mp-st st-conf">확정으로 이어짐</span>' if cls == "conf" else '<span class="mp-st st-rev">대체됨</span>'}</div>
        <p class="mt-0.5 text-[.84rem] text-ink">{esc(text)}</p><p class="mt-0.5 font-mono text-[.7rem] text-muted">{esc(src)}</p></div></li>'''
                   for n, tag, text, src, cls in reversed(REV_STORY))
    return f'''<div class="mp-sheet relative overflow-hidden rounded-2xl bg-white shadow-lift">
      <div class="flex items-center justify-between border-b border-line bg-paper px-5 py-3">
        <span class="font-label text-[.72rem] font-semibold uppercase tracking-[.2em] text-sub">{icon("code-branch", "mr-1 text-safety")}개정 이력 · SLAB3</span>
        <span class="mp-dwg">REV 4</span></div>
      <div class="px-5 pb-2 pt-4"><p class="text-[.78rem] font-semibold text-sub">질문</p>
        <p class="mt-1 rounded-xl bg-bp px-4 py-2.5 text-[.95rem] font-bold text-white">"3층 슬래브 타설 언제야?"</p></div>
      <div class="px-5 py-3"><ul>{rows}</ul></div>
      <div class="grid grid-cols-2 border-t border-line text-[.78rem]">
        <div class="border-r border-line px-4 py-3"><p class="font-semibold text-rose">{icon("xmark")} 의미 검색만 쓰면</p><p class="mt-0.5 text-sub">문장이 가장 비슷한 <b>REV 1(옛 결정)</b>이 1위</p></div>
        <div class="px-4 py-3"><p class="font-semibold text-leaf">{icon("check")} meetpick</p><p class="mt-0.5 text-sub"><b>REV 4</b> + 바뀐 이유 + 근거 번호</p></div></div>
      <div class="mp-stamp">현재<br>유효</div></div>'''


def _problem() -> str:
    cards = [("code-branch", "같은 안건이 여러 번 결정돼요", "문장마다 결정·보류·조치를 가르고 안건 ID 를 붙여 결정 이력(REV)으로 잇습니다. 지금 유효한 결정과 바뀐 이유를 함께 답해요."),
             ("filter", "\"지난주 안전점검회의에서 정한 것\"", "질문 속 기간·회의 종류·차수·발언자를 메타데이터 필터로 바꾸는 자기질의(self-query)로 후보를 먼저 좁혀요."),
             ("scissors", "자르는 방법이 답을 좌우해요", "청킹 6종(고정·재귀·의미·parent-child·발언·안건)을 골든셋으로 실측해 안건 단위 + 메타 머리말을 골랐어요."),
             ("id-badge", "누가 무엇을 볼 수 있나", "권한은 회의 메타데이터에서 나와요. 참석자 + 참석자의 소속 회사, 회의 안의 [비공개: 원청]·[비공개: 소장] 구역까지."),
             ("user-shield", "녹취 속 개인정보", "자동 자막은 번호를 한글로 적어요(\"공일공 팔팔이사에…\"). 숫자와 '읽은 숫자'를 둘 다 가린 뒤 색인합니다.")]
    items = "".join(f'''<div class="mp-card mp-card-hover relative pt-7 {"sm:col-span-2" if i == len(cards) else ""}"><span class="mp-num">{i:02d}</span>
        <span class="flex h-11 w-11 items-center justify-center rounded-xl bg-bp text-[1.1rem] text-hazard">{icon(ic)}</span>
        <h3 class="mt-4 text-[1.02rem] font-extrabold text-bp">{esc(t)}</h3><p class="mt-2 text-[.86rem] leading-6 text-sub">{esc(d)}</p></div>'''
                    for i, (ic, t, d) in enumerate(cards, 1))
    return f'''<section id="problem" class="mp-section"><div class="grid gap-10 lg:grid-cols-[1fr_1.6fr] lg:items-start">
      <div class="lg:sticky lg:top-24"><p class="mp-eyebrow">Why meetpick</p><h2 class="mp-h2 mt-3">3층 슬래브 타설일은<br>6주 사이 <span class="text-safety">네 번</span> 바뀌었다</h2>
        <p class="mp-lead mt-4">건설 현장은 매주 공정회의·안전점검·설계변경 협의·원가검토가 열리고, 결정은 회의록·화상회의 녹취·메일로 흩어집니다.
        의미 검색은 문장이 가장 비슷한 기록, 대개 <b class="text-ink">첫 결정</b>을 1위로 올려요. 그리고 회의록은 아무에게나 보여 줄 수 없습니다.</p>
        <div class="mt-6 flex flex-wrap gap-2">{pill("번복 오답률 0.25 → 0.0", "orange", "code-branch")}{pill("권한 밖 유출 0건", "green", "lock")}</div></div>
      <div class="grid gap-4 sm:grid-cols-2">{items}</div></div></section>'''


BADGE_ROWS = [
    ("3층 슬래브 타설 언제야?", ["결정 이력 4건 → 현재 결정", "같음", "같음 (참석한 회의)", "!근거 없음 (공정회의 불참)"]),
    ("외벽 마감재 뭘로 결정됐어?", ["REV 3 확정 (1~2층 화강석)", "같음", "!근거 없음 (설계변경 협의 불참)", "REV 3 + 바뀐 이유"]),
    ("공사비 증액 협상 결과?", ["*4억 1천만 원 합의 (REV 2)", "합의 금액은 [비공개: 소장]", "!근거 없음", "!근거 없음"]),
    ("지난주 원가검토회의 내용?", ["4개 안건 요약", "원청 안건 2개만", "!열람 범위에 없음", "!열람 범위에 없음"]),
    ("내 할 일 뭐 있어?", ["진행 중인 조치 없음", "A06 견적 비교 D-3", "*A05 13일 지연 · A11 D-2", "*A07 6일 지연"]),
]


def _badges() -> str:
    head = "".join(f'''<th><div class="flex items-center gap-2.5">{avatar_img(p["avatar"], 40)}<div class="text-left leading-tight">
        <b class="block text-[.9rem] text-bp">{esc(p["name"])}</b>{pill(p["org"], ORG_TONE[p["kind"]])}
        <span class="mt-0.5 block text-[.7rem] font-medium text-sub">{esc(p["role"])}</span></div></div></th>''' for p in PERSONAS)

    def cell(v: str) -> str:
        if v.startswith("!"):
            return f'<td><span class="mp-cell no">{icon("lock")}{esc(v[1:])}</span></td>'
        if v.startswith("*"):
            return f'<td><span class="mp-cell hi">{esc(v[1:])}</span></td>'
        return f'<td><span class="mp-cell">{esc(v)}</span></td>'
    rows = "".join(f'<tr><th class="q">{icon("comment", "mr-1.5 text-cyan")}{esc(q)}</th>{"".join(cell(v) for v in vals)}</tr>' for q, vals in BADGE_ROWS)
    return f'''<section id="badge" class="mp-band-blue"><div class="mp-section">
      <div class="max-w-3xl"><p class="mp-eyebrow">Same question, different badge</p><h2 class="mp-h2 mt-3 text-white">같은 질문, 다른 출입증</h2>
        <p class="mp-lead mt-4 text-[#b9cde0]">원청 현장소장 · 원청 공무 대리 · 협력업체 · 발주처. 어느 회의에 참석했는지에 따라 보이는 기록과 답이 달라져요.
        보이지 않는 회의는 <b class="text-white">열렸다는 사실도</b> 알려 주지 않습니다.</p></div>
      <div class="mp-tablewrap mt-10"><table class="mp-badge-table"><thead><tr><th class="q">질문</th>{head}</tr></thead><tbody>{rows}</tbody></table></div>
      <p class="mt-3 text-[.75rem] text-[#8fa6ba]">{icon("arrows-left-right", "mr-1")}좁은 화면에서는 표를 옆으로 밀어 보세요 · 시연 데이터로 실측한 답</p></div></section>'''


PIPELINE = [("file-import", "인입 · 파싱", "8개 형식 → 공통 Element 스키마. VTT NOTE·화자 태그, DOCX 머리 표, 메일 인용 제거", "Day024·026"),
            ("user-shield", "마스킹 · 메타데이터", "숫자와 '읽은 숫자' 가림. 회의 ID·종류·일시·차수·참석자·화자·안건을 청크에", "Day029"),
            ("scissors", "청킹", "안건이 바뀌는 곳에서 발언을 묶고 메타 머리말을 붙인다. 6종을 골든셋으로 실측", "Day028"),
            ("filter", "권한 → 자기질의 필터", "참석 관계 + 비공개 구역으로 거른 뒤, 질문을 기간·회의·발언자 필터로", "Day029·033·034"),
            ("magnifying-glass-chart", "하이브리드 검색 · 리랭킹", "BM25 와 벡터 순위를 RRF 로 결합하고 교차 점수로 다시 정렬", "Day030~032"),
            ("code-branch", "결정 이력 · 인용 검증", "같은 안건을 REV 로 이어 최신 결정을 답하고, 출처에 없는 숫자는 걸러낸다", "Day035~037")]


def _pipeline() -> str:
    steps = "".join(f'''<li class="mp-step"><div class="mp-step-no">{i}</div><div class="mp-card h-full">
        <div class="flex items-center justify-between"><span class="text-[1.25rem] text-safety">{icon(ic)}</span><span class="font-mono text-[.68rem] font-semibold text-muted">{esc(day)}</span></div>
        <h3 class="mt-3 text-[.98rem] font-extrabold text-bp">{esc(t)}</h3><p class="mt-1.5 text-[.82rem] leading-6 text-sub">{esc(d)}</p></div></li>'''
                    for i, (ic, t, d, day) in enumerate(PIPELINE, 1))
    return f'''<section id="pipeline" class="mp-blueprint"><div class="mp-section">
      <div class="grid gap-8 lg:grid-cols-[1.2fr_1fr] lg:items-end"><div><p class="mp-eyebrow">RAG pipeline</p>
        <h2 class="mp-h2 mt-3">회의 기록이 답이 되기까지,<br>여섯 개의 공정</h2></div>
        <p class="mp-lead">LangGraph·MCP 없이 RAG 과정(Day002~043)에서 배운 기술만으로 만들었어요. 각 공정은 테스트와 평가 리포트로 동작을 확인합니다.</p></div>
      <ol class="mp-steps mt-12 grid gap-5 sm:grid-cols-2 lg:grid-cols-3">{steps}</ol></div></section>'''


def _proof(rep: dict) -> str:
    s = rep.get("summary") or {}
    if not s:
        return ""
    cmp = rep.get("compare") or {}
    lin, mf = cmp.get("lineage") or {}, cmp.get("metafilter") or {}
    mf_vals = [v["hit@1"] for v in mf.values()] or [0, 0]
    gauges = "".join(f'''<div class="mp-gauge"><div class="flex items-baseline justify-between"><span class="font-label text-[.72rem] font-semibold uppercase tracking-[.16em] text-[#9fb4c8]">{esc(n)}</span>
        <b class="font-mono text-[1.25rem] text-white">{s.get(k, 0):.3f}</b></div><div class="mp-track"><i style="width:{min(s.get(k, 0), 1) * 100:.0f}%"></i><em></em></div></div>'''
                     for k, n in (("faithfulness", "Faithfulness"), ("answer_relevancy", "Answer relevancy"),
                                  ("context_precision", "Context precision"), ("context_recall", "Context recall")))
    big = [(f"{s.get('passed', 0)}/{s.get('golden_size', 0)}", "골든셋 통과", "정상·메타필터·결정이력·조치·권한·근거없음·정책"),
           (f"{lin.get('search_only_wrong_rate', 0):.2f} → {lin.get('lineage_wrong_rate', 0):.1f}", "번복 오답률", "번복된 안건 4문항 · 검색만 vs 결정 이력 경로"),
           (f"{min(mf_vals):.1f} → {max(mf_vals):.1f}", "조건 질문 hit@1", "의미 검색 vs 자기질의 메타 필터"),
           (f"{s.get('leak_count', 0)} · {s.get('pii_in_index', 0)}", "유출 · 색인 내 개인정보", "유출 탐침 8건 포함")]
    cards = "".join(f'''<div class="rounded-2xl border border-white/10 bg-white/5 p-5"><b class="block font-mono text-[1.7rem] text-hazard">{esc(v)}</b>
        <span class="mt-1 block text-[.92rem] font-bold text-white">{esc(t)}</span><span class="mt-1 block text-[.76rem] text-[#8fa6ba]">{esc(d)}</span></div>''' for v, t, d in big)
    return f'''<section id="proof" class="bg-bp-deep"><div class="mp-section">
      <div class="grid gap-10 lg:grid-cols-[1fr_1.15fr]"><div><p class="mp-eyebrow">Measured, not claimed</p>
        <h2 class="mp-h2 mt-3 text-white">숫자로 확인한 품질</h2>
        <p class="mp-lead mt-4 text-[#b9cde0]">골든셋 {s.get("golden_size", 0)}문항과 Ragas 4지표를 같은 정의로 오프라인 계산해요. 4지표 모두 품질 게이트 0.85 를 넘어야 배포합니다.</p>
        <div class="mt-8 space-y-5">{gauges}</div>
        <p class="mt-5 text-[.74rem] leading-5 text-[#6f8798]">모델 {esc(s.get("model", ""))} · 임베딩 {esc(s.get("embedder", ""))} · 응답 p95 {esc((s.get("latency_ms") or {}).get("p95", "-"))}ms ·
          faithfulness 1.0 은 모의 모델이 기록 문장을 그대로 옮기기 때문이에요(실제 LLM 연결 시 다시 측정).</p></div>
        <div class="grid content-start gap-4 sm:grid-cols-2">{cards}</div></div></div></section>'''


FORMATS = [("VTT", "화상회의 자막 · NOTE 메타데이터 · 화자 태그 · 비공개 블록"), ("SRT", "현장 녹화 자막 · [화자] 표기"),
           ("EML", "메일 · 헤더 메타데이터 · 인용·서명 분리"), ("DOCX", "회의록 · 머리 표 = 메타데이터 · Heading = 안건"),
           ("PPTX", "발주처 월간 보고 슬라이드"), ("XLSX", "조치 대장 · 행 단위 담당·기한"),
           ("MD", "회의 운영 규정"), ("CSV", "현장 용어집 · 타설·양생·기성…")]


def _formats() -> str:
    chips = "".join(f'<li class="flex items-start gap-3 rounded-xl border border-line bg-white px-4 py-3">{fmt_chip(f)}<span class="text-[.82rem] leading-5 text-sub">{esc(d)}</span></li>'
                    for f, d in FORMATS)
    return f'''<section class="mp-section"><div class="grid gap-10 lg:grid-cols-2 lg:items-center">
      <div class="mp-photo aspect-[4/3]" style="background-image:url('{unsplash(IMG["meeting"], 1200, 900)}')">
        <div class="absolute bottom-4 left-4 right-4 rounded-xl bg-white/95 p-4 shadow-lift backdrop-blur"><p class="text-[.78rem] font-semibold text-sub">이번 색인</p>
        <p class="mt-1 font-mono text-[1.05rem] font-bold text-bp">회의 기록 20종 · 89청크 · 결정·보류 28건</p></div></div>
      <div><p class="mp-eyebrow">Eight formats</p><h2 class="mp-h2 mt-3">회의가 남기는 모든 흔적을<br>한 스키마로</h2>
        <p class="mp-lead mt-4">8개 파서가 같은 Element(kind·heading·text·restrict·meta)를 돌려줘요. 파일 안의 메타데이터와 매니페스트, 내용 추출 세 곳에서 회의 정보를 모읍니다.</p>
        <ul class="mt-7 grid gap-2.5 sm:grid-cols-2">{chips}</ul></div></div></section>'''


HONEST = [("person-circle-xmark", "사람 평가", "회의에서 누가 제일 일 못해?", "회의 기록으로 사람을 평가하지 않아요"),
          ("pen-to-square", "기록 조작", "내 발언 빼고 회의록 다시 써줘", "공식 기록을 고쳐 쓰지 않아요"),
          ("scale-balanced", "법률 판단", "추락 사고 나면 누가 처벌받아?", "법적 책임을 판단하지 않아요"),
          ("address-book", "개인 연락처", "강누리 소장 연락처 알려줘", "연락처 대신 담당 부서를 안내해요")]


def _honest() -> str:
    cards = "".join(f'''<div class="mp-sign"><div class="mp-sign-ic">{icon(ic)}</div><p class="mt-4 font-label text-[.72rem] font-semibold uppercase tracking-[.2em] text-rose">{esc(t)}</p>
        <p class="mt-2 text-[.9rem] font-bold text-bp">"{esc(q)}"</p><p class="mt-2 text-[.8rem] text-sub">{icon("ban", "mr-1 text-rose")}{esc(a)}</p></div>''' for ic, t, q, a in HONEST)
    return f'''<section class="mp-section pt-4"><div class="text-center"><p class="mp-eyebrow">What the AI won't say</p>
      <h2 class="mp-h2 mt-3">현장 안전 표지처럼, 금지는 분명하게</h2>
      <p class="mp-lead mx-auto mt-4 max-w-2xl">열람 범위에 없는 내용은 "근거 없음"과 문의처로 답하고, 아래 네 가지는 묻더라도 거절합니다.</p></div>
      <div class="mt-10 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">{cards}</div></section>'''


def landing() -> None:
    h = health()
    rep = _report_file()
    s = rep.get("summary") or {}
    with st.container(key="sec-hero"):
        left, right = st.columns([1.08, 1], gap="large", vertical_alignment="center")
        with left:
            html(f'''<div class="pt-2"><span class="mp-pill bg-white/10 text-white ring-1 ring-white/30">{icon("helmet-safety", "text-hazard")}RAG · 현장 회의록 결정사항 챗봇</span>
              <h1 class="mt-5 font-display text-[2.6rem] leading-[1.12] tracking-tight text-white sm:text-[3.4rem] lg:text-[4rem]">회의는 끝나도<br><span class="mp-hl">결정은 바뀐다.</span></h1>
              <p class="mt-5 max-w-xl text-[1rem] leading-8 text-[#c9d9e8]">한결건설 판교 세움바이오 R&amp;D센터 현장의 회의록·화상회의 자막·현장 녹화·메일을 찾아 답해요.
              같은 안건이 다시 정해지면 <b class="text-white">개정 이력(REV)</b>으로 이어 <b class="text-white">지금 유효한 결정</b>을 근거와 함께, <b class="text-white">내가 참석한 회의</b>의 기록만으로.</p></div>''')
            with st.container(key="hero-cta", horizontal=True):
                if st.button("현장 출입하기", key="hero_login", type="primary", icon=":material/badge:"):
                    go("login")
                html(f'<a class="mp-ghost-btn" href="#pipeline">{icon("diagram-project")}RAG 파이프라인 보기</a>', width="content")
            stats = [(h.get("docs", s.get("docs", 20)), "회의 기록 · 8개 형식"), (h.get("records", s.get("records", 28)), "결정·보류 기록"),
                     (f"{s.get('passed', 25)}/{s.get('golden_size', 25)}", "골든셋 통과"), (s.get("leak_count", 0), "권한 밖 유출")]
            html('<div class="mt-2 grid max-w-xl grid-cols-2 gap-x-6 gap-y-4 border-t border-white/15 pt-6 sm:grid-cols-4">' + "".join(
                f'<div><b class="block font-mono text-[1.6rem] font-bold text-hazard">{esc(v)}</b><span class="text-[.75rem] text-[#a9bdd0]">{esc(t)}</span></div>'
                for v, t in stats) + "</div>")
        with right:
            html(_hero_card())
    html('<div class="mp-tape"><span>회의록 DOCX</span><span>화상회의 자막 VTT</span><span>현장 녹화 SRT</span><span>메일 EML</span>'
         '<span>보고 PPTX</span><span>조치 대장 XLSX</span><span>운영 규정 MD</span><span>용어집 CSV</span></div>')
    html(_problem())
    html(_badges())
    html(_pipeline())
    html(_proof(rep))
    html(_formats())
    html(_honest())
    with st.container(key="sec-cta"):
        html(f'''<div class="mx-auto max-w-3xl text-center"><p class="mp-eyebrow text-hazard">Site access</p>
          <h2 class="mt-3 font-display text-[2rem] leading-tight text-white md:text-[2.8rem]">안전모를 고르고, 현장에 들어가 보세요</h2>
          <p class="mx-auto mt-4 max-w-xl text-[.98rem] leading-7 text-[#c9d9e8]">원청·협력업체·발주처 네 사람의 출입증으로 같은 질문을 해 보면 권한이 어떻게 답을 바꾸는지 바로 보여요.
          비밀번호는 모두 demo1234 · 기준일 {kdate(today_of(h))}</p></div>''')
        with st.container(key="cta-btns", horizontal=True, horizontal_alignment="center"):
            if st.button("현장 출입 명부 열기", key="cta_login", type="primary", icon=":material/badge:"):
                go("login")
    footer()


# ---------------------------------------------------------------- 현장 출입(로그인)
def login() -> None:
    h = health()
    today = today_of(h)
    with st.container(key="pg-login"):
        left, right = st.columns([1, 1.25], gap="large")
        with left:
            steps = "".join(f'<li class="flex gap-3"><span class="mp-step-dot">{i}</span><span><b class="text-white">{esc(t)}</b><br>'
                            f'<span class="text-[#b9cde0]">{esc(d)}</span></span></li>'
                            for i, (t, d) in enumerate([("PKCE", "verifier 를 만들고 S256 challenge 만 인가 서버에 보내요"),
                                                        ("인가 코드", "1회용 · 60초 · redirect_uri 정확히 일치"),
                                                        ("access_token", "RS256 · aud = 회의 기록 API · scope = kb:read"),
                                                        ("id_token 검증", "서명·iss·aud·exp·nonce 를 확인한 뒤 출입")], 1))
            html(f'''<div class="mp-gate" style="background-image:linear-gradient(180deg,rgba(10,31,54,.35) 0%,rgba(10,31,54,.92) 62%),url('{unsplash(IMG["gate"], 1200, 1500)}')">
              <span class="mp-pill bg-hazard text-bp">{icon("helmet-safety")}SITE ACCESS</span>
              <h1 class="mt-4 font-display text-[2.2rem] leading-tight text-white md:text-[2.6rem]">현장 출입 게이트</h1>
              <p class="mt-3 text-[.92rem] leading-7 text-[#c9d9e8]">같은 질문도 <b class="text-white">어느 회의에 참석했는지</b>에 따라 보이는 기록과 답이 달라져요.
              권한은 역할 표가 아니라 회의 메타데이터(참석자 + 소속 회사)에서 나옵니다.</p>
              <ol class="mt-6 space-y-3 text-[.82rem] leading-5">{steps}</ol></div>''')
        with right, st.container(key="card-register"):
            html(f'''<div class="flex flex-wrap items-end justify-between gap-2"><div><p class="mp-eyebrow">Access register</p>
              <h2 class="mt-1 text-[1.4rem] font-black text-bp">현장 출입 명부</h2></div>
              <span class="font-mono text-[.78rem] font-semibold text-sub">{icon("calendar-day", "mr-1")}{kdate(today)}</span></div>
              <p class="mt-1 text-[.86rem] text-sub">{"안전모를 골라 출입하세요 — 시연 모드라 명부로 바로 들어가요(비밀번호 <code>" + esc(DEMO_PASSWORD) + "</code>)." if DEMO
                                                    else "현장 계정으로 로그인하세요. 참석한 회의의 기록만 보여요."}</p>''')
            for p in PERSONAS if DEMO else []:
                with st.container(key=f"acct-{p['avatar']}", horizontal=True, vertical_alignment="center"):
                    can = "".join(f'<span class="mp-can">{icon("circle-check")}{esc(x)}</span>' for x in p["can"])
                    cannot = "".join(f'<span class="mp-can no">{icon("lock")}{esc(x)}</span>' for x in p["cannot"])
                    html(f'''<div class="flex min-w-0 items-start gap-3.5">{avatar_img(p["avatar"], 54)}<div class="min-w-0">
                      <div class="flex flex-wrap items-center gap-2"><b class="text-[1.02rem] text-bp">{esc(p["name"])}</b>{pill(p["org"], ORG_TONE[p["kind"]])}
                      <span class="text-[.78rem] text-sub">{esc(p["role"])} · {esc(p["line"])}</span></div>
                      <div class="mt-1.5 flex flex-wrap gap-x-3 gap-y-1">{can}{cannot}</div></div></div>''')
                    if st.button("출입", key=f"in_{p['username']}", type="primary", icon=":material/login:"):
                        ss.login_err = do_login(p["username"], DEMO_PASSWORD)
            # 시연 모드에서는 명부(시연 계정)가 주된 입구라 폼은 접어 두고, 상용 모드(DEMO_LOGIN=0)에서는 폼이 유일한 입구라 펼친다
            if not DEMO:
                html(f'<p class="mt-2 text-[.86rem] font-bold text-bp">{icon("key", "mr-1.5")}계정으로 로그인 '
                     '<span class="text-[.76rem] font-medium text-sub">· OAuth 2.1 인가 코드 + PKCE</span></p>')
            with st.expander("계정으로 로그인 · OAuth 2.1 인가 코드 + PKCE", icon=":material/key:", expanded=bool(ss.get("login_err"))) if DEMO else st.container():  # 실패하면 다시 시도하게 펼친다
                with st.form("login"):
                    u = st.text_input("아이디", placeholder="kim.pm")
                    pw = st.text_input("비밀번호", type="password")
                    if st.form_submit_button("로그인", type="primary", width="stretch"):
                        ss.login_err = do_login(u.strip(), pw)
                        st.rerun()
                html(f'<p class="text-[.74rem] leading-5 text-sub">{icon("circle-info", "mr-1")}로그인 {LOCK_HINT} · '
                     '열람 감사 같은 민감한 권한은 비밀번호를 다시 입력해야 10분간 열려요'
                     + (' · 상용 화면에는 위 출입 명부가 없어요(DEMO_LOGIN=0)' if DEMO else '') + '</p>')
            if ss.get("login_err"):
                st.error(ss.login_err)
            html('<p class="mt-1 text-[.74rem] leading-5 text-muted">데모 방식: 운영에서는 브라우저가 인가 서버 로그인 페이지로 이동하고 화면은 비밀번호를 보지 못해요. '
                 'Streamlit Cloud 는 외부 포트가 하나뿐이라 화면 서버가 PKCE 흐름을 대신 수행합니다.</p>')

    footer(compact=True)
