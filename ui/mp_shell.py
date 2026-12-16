"""전 페이지 공통 셸 — 상단바(로고·메뉴·사용자)·플래시·페이지 머리·푸터.

상단바는 st.container(key="mp-topbar", horizontal=True) 하나에 로고·메뉴·버튼을 같은 줄로 넣는다(스크롤해도 붙어 있다).
"""
from __future__ import annotations

import datetime as dt

import streamlit as st

from mp_client import PAGES, go, logout, persona, ss
from mp_kit import avatar_img, esc, html, icon, pill, totop


def brand_html(dark: bool = False) -> str:
    return (f'<span class="inline-flex items-center gap-2.5"><span class="mp-mark h-9 w-9"></span><span class="leading-none">'
            f'<b class="block text-[1.25rem] font-black tracking-tight {"text-white" if dark else "text-bp"}">meet<i class="not-italic text-safety">pick</i><span class="ml-1.5 rounded bg-safety px-1.5 py-0.5 align-middle font-mono text-[.6rem] font-extrabold tracking-[.14em] text-white">RAG</span></b>'
            f'<small class="mt-1 block font-label text-[.6rem] font-semibold tracking-[.22em] {"text-cyan-light" if dark else "text-sub"}">SITE DECISION RECORD</small></span></span>')


def topbar() -> None:
    u = ss.user
    with st.container(key="mp-topbar", horizontal=True, vertical_alignment="center"):
        if st.button("meetpick", key="logo", type="tertiary", help="처음으로"):
            go("chat" if u else "landing")
        if not u:
            if ss.page == "landing":
                html('<nav class="mp-navlinks hidden items-center gap-1 pl-3 lg:flex"><a href="#problem">왜 필요한가</a><a href="#badge">출입증별 답</a>'
                     '<a href="#pipeline">RAG 파이프라인</a><a href="#proof">검증 결과</a></nav>', width="content")
            st.space("stretch")
            if ss.page != "login" and st.button("현장 출입", key="top_login", type="primary", icon=":material/badge:"):
                go("login")
            return
        with st.container(key="mp-nav", horizontal=True, vertical_alignment="center", gap=None):
            for key, (label, ic, *_rest) in PAGES.items():
                if st.button(label, key=f"nav_{key}", icon=ic, type="primary" if ss.page == key else "tertiary"):
                    go(key)
        st.space("stretch")
        p = persona(u["username"])
        html(f'''<div class="mp-hide-sm flex items-center gap-2.5">{avatar_img(p["avatar"], 38, "mp-av ring-2 ring-white")}
          <span class="leading-tight"><b class="block text-sm text-bp">{esc(u["name"])}</b>
          <span class="text-[.72rem] text-sub">{esc(u.get("org") or "")} · {esc(u.get("role") or "")}</span></span></div>''', width="content")
        if st.button("퇴근", key="nav_out", type="tertiary", icon=":material/logout:", help="로그아웃"):
            logout()


def flash() -> None:
    if ss.flash:
        html(f'<div class="flex items-center gap-3 rounded-xl border border-leaf/30 bg-leaf-soft px-4 py-3 text-sm font-semibold text-leaf">'
             f'{icon("helmet-safety")}<span>{esc(ss.flash)}</span></div>')
        ss.flash = None


def page_head(page: str, today: dt.date, me: dict) -> None:
    """도면 번호(DWG)가 붙은 페이지 머리 — 오른쪽은 기준일·내 열람 범위."""
    label, _, no, title, desc = PAGES[page]
    html(f'''<div class="mp-pagehead flex flex-wrap items-end justify-between gap-4">
      <div class="min-w-0 max-w-3xl"><div class="flex items-center gap-2"><span class="mp-dwg">DWG {esc(no)}</span>
        <span class="font-label text-[.72rem] font-semibold uppercase tracking-[.2em] text-sub">{esc(label)}</span></div>
        <h1 class="mt-2 text-[1.6rem] font-black tracking-tight text-bp md:text-[1.9rem]">{esc(title)}</h1>
        <p class="mt-1 text-[.9rem] leading-6 text-sub">{esc(desc)}</p></div>
      <div class="flex flex-wrap gap-2">{pill(f"기준일 {today:%Y-%m-%d}", "gray", "calendar-day")}
        {pill(f"열람 회의 {me.get('visible_meetings', 0)}건", "cyan", "eye")}{pill(f"열람 청크 {me.get('visible_chunks', 0)}개", "gray", "cubes")}</div></div>''')


def status_footer(h: dict, me: dict, today: dt.date) -> None:
    ok = h.get("status") == "ok"
    html(f'''<div class="mp-statusbar flex flex-wrap items-center gap-x-5 gap-y-1">
      <span class="inline-flex items-center gap-1.5"><i class="mp-dot {"" if ok else "warn"}"></i><b>{"정상" if ok else "점검"}</b></span>
      <span>기준일 <b>{today:%Y-%m-%d}</b></span><span>열람 회의 <b>{me.get("visible_meetings", 0)}</b></span>
      <span>열람 청크 <b>{me.get("visible_chunks", 0)}</b></span><span>검색 전략 <b>{esc(h.get("strategy", "-"))}</b></span>
      <span>모델 <b>{esc(h.get("model", "-"))}</b></span><span>임베딩 <b>{esc(h.get("embedder", "-"))}</b></span>
      <span class="ml-auto">© 한결건설(가상) · meetpick · 교육용 가상 데이터</span></div>''')


def footer(compact: bool = False) -> None:
    """랜딩은 소개형 푸터, 현장 출입은 짧은 화면에 맞춘 간결한 푸터를 둔다."""
    if compact:
        html(f'''<footer class="mp-footer mp-footer-compact"><div class="mx-auto flex max-w-site flex-wrap items-center justify-between gap-5 px-5 py-6 md:px-10">
          <div>{brand_html(True)}</div>
          <div class="mp-foot-notes"><span>{icon("shield-halved")}OAuth 2.1 + PKCE</span>
            <span>{icon("users")}참석자·소속 회사 기준 열람</span><span>{icon("helmet-safety")}교육용 가상 현장 데이터</span></div>{totop()}</div>
          <div class="border-t border-white/10"><div class="mx-auto flex max-w-site flex-wrap items-center justify-between gap-2 px-5 pb-5 pt-4 text-[.75rem] text-[#6f8798] md:px-10">
            <span>© 2027 meetpick · 한결건설 판교 세움바이오 R&amp;D센터 신축공사 현장(가상)</span>
            <span>사진 Unsplash · 아이콘 Font Awesome · 교육용 가상 서비스</span></div></div></footer>''')
        return
    html(f'''<footer class="mp-footer"><div class="mx-auto grid max-w-site gap-8 px-5 py-12 md:grid-cols-[2fr_1fr_1fr_1fr] md:px-10">
      <div>{brand_html(True)}<p class="mt-4 text-[.8rem] leading-6 text-[#8fa6ba]">한결건설 판교 세움바이오 R&amp;D센터 신축공사 현장(가상)<br>
        현장 회의록 결정사항 RAG 챗봇 · LG CNS AI캠퍼스 「MCP 기반 Agentic AI」 RAG 프로젝트 예시<br>
        이 사이트의 모든 회사·인물·연락처·회의 기록은 교육용 가상 데이터입니다.</p></div>
      <div><h5>기능</h5><a href="#problem">결정 이력(REV)</a><a href="#badge">참석 관계 권한</a><a href="#pipeline">RAG 파이프라인</a></div>
      <div><h5>품질</h5><a href="#proof">골든셋 · Ragas</a><span>유출 탐침 8종</span><span>청킹 6종 실측</span></div>
      <div><h5>보안</h5><span>OAuth 2.1 + PKCE</span><span>OIDC id_token</span><span>step-up 열람 감사</span></div></div>
      <div class="border-t border-white/10"><div class="mx-auto flex max-w-site flex-wrap items-center justify-between gap-2 px-5 py-5 text-[.75rem] text-[#6f8798] md:px-10">
        <span>© 2027 meetpick · 교육용 가상 서비스</span><span>사진 Unsplash · 아이콘 Font Awesome · 글꼴 Pretendard · G마켓 산스(눈누) · Google Fonts</span>{totop()}</div></div></footer>''')
