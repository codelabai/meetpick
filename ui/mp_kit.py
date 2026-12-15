"""meetpick 화면 부품 — 디자인 자산 · 배지 · 공정표 스트립 · 개정 이력표 · 표제란. 모든 동적 텍스트는 esc() 를 거친다(OWASP LLM05).

- load_assets(): 웹폰트(구글)·아이콘(Font Awesome) → theme.css(위젯·테마 장식) → tailwind.css(유틸리티) → 로고 마크
- html() = st.html: 마크다운을 거치지 않아 들여쓰기·특수문자가 깨지지 않는다. 단, 인라인 <svg> 와 data:image/svg+xml 은 지운다
- svg() = st.markdown(unsafe_allow_html): 공정표 스트립처럼 SVG 가 꼭 필요한 조각만 이것으로 그린다

도면에서 가져온 장치
  공정표 스트립   6주 간트 위에 회의를 종류별 기호로 찍고 기준일을 빨간 선으로 — 회의 메타데이터를 한눈에
  개정 이력표     도면의 REV 표 그대로: 같은 안건이 다시 결정될 때마다 REV 가 올라가고, 대체된 결정에는 취소선
  표제란          도면 오른쪽 아래의 칸: 공사명·도면명·작성자(로그인 사용자)·기준일·권한
"""
from __future__ import annotations

import base64
import datetime as dt
import html as _html
import math
from functools import lru_cache
from pathlib import Path

import streamlit as st

UI = Path(__file__).resolve().parent
ASSETS = UI / "assets"
WEB_FONTS = ("https://cdn.jsdelivr.net/gh/fonts-archive/GmarketSans/GmarketSans.css",
             "https://fonts.googleapis.com/css2?family=Oswald:wght@500;600;700"
             "&family=IBM+Plex+Mono:wght@500;600;700&display=swap",
             "https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.5.2/css/all.min.css")
WEEK = "월화수목금토일"

# ---------------------------------------------------------------- 사진 (Unsplash 무료 라이선스 — 장면을 직접 보고 골랐다)
IMG = {"hero": "1626885930974-4b69aa21bbf9",      # 안전모 쓴 두 기술자가 철근 배근 현장을 가리킨다
       "gate": "1541888946425-d81bb19240f5",      # 슬래브 위에 선 작업자들(로그인 '현장 출입 게이트')
       "rebar": "1504307651254-35680f356dfd",     # 위에서 본 철근 작업
       "meeting": "1552664730-d307ca884978",      # 회의 — 지원 형식 섹션
       "drawing": "1503387762-592deb58ef4e",      # 도면에 표시하는 손 — 파이프라인 섹션
       "crane": "1535732759880-bbd5c7265e3f"}     # 타워크레인 — CTA


def unsplash(photo_id: str, w: int = 1600, h: int | None = None) -> str:
    return f"https://images.unsplash.com/photo-{photo_id}?auto=format&fit=crop&w={w}{f'&h={h}' if h else ''}&q=80"


# 맨 위로 버튼(푸터의 data-totop) — Streamlit 은 window 가 아니라 stMain 이 스크롤하므로 가장 가까운 스크롤 컨테이너를 올린다.
# DOMPurify 가 onclick 속성을 지우므로 문서에 위임 리스너를 한 번만 심는다(세션마다 window 플래그로 중복 방지). 담긴 요소는 theme.css 가 숨긴다.
TOTOP_JS = """<script id="totop-js">(() => {
  if (window.__totop) return; window.__totop = true;
  document.addEventListener("click", (ev) => {
    const btn = ev.target.closest && ev.target.closest("[data-totop]");
    if (!btn) return;
    ev.preventDefault();
    const behavior = window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth";
    for (let n = btn.parentElement; n && n !== document.documentElement; n = n.parentElement) {
      const oy = getComputedStyle(n).overflowY;
      if ((oy === "auto" || oy === "scroll" || oy === "overlay") && n.scrollHeight > n.clientHeight + 1) { n.scrollTo({top: 0, behavior}); return; }
    }
    window.scrollTo({top: 0, behavior});
  });
})();</script>"""


def load_assets() -> None:
    """웹폰트·아이콘(@import) → 디자인 시스템(theme.css) → Tailwind 유틸리티 → 로고 마크. 스타일만 있는 st.html 은 공간을 차지하지 않는다."""
    st.html("<style>" + "".join(f'@import url("{u}");' for u in WEB_FONTS) + "</style>")
    st.html(UI / "theme.css")
    st.html(UI / "tailwind.css")
    st.html(TOTOP_JS, unsafe_allow_javascript=True)
    mark = base64.b64encode((ASSETS / "mark.svg").read_bytes()).decode()
    st.html(f'<style>.mp-mark,.st-key-logo button::before{{background-image:url("data:image/svg+xml;base64,{mark}")}}</style>')


def totop() -> str:
    """푸터의 맨 위로 버튼 — 꾸밈은 theme.css 의 .mp-top, 동작은 TOTOP_JS."""
    return ('<button type="button" class="mp-top" data-totop aria-label="맨 위로 이동" title="맨 위로"><span class="mp-top-in"><span class="mp-top-tri" aria-hidden="true"><i class="fa-solid fa-arrow-up"></i></span><span class="mp-top-tx"><small>Top floor</small><b>최상층으로</b></span></span></button>')


# ---------------------------------------------------------------- 기본 조각
def esc(s) -> str:
    return _html.escape(str(s if s is not None else ""), quote=True)


def html(x: str, width="stretch") -> None:
    st.html(x, width=width)


def svg(x: str) -> None:
    st.markdown(x, unsafe_allow_html=True)


def icon(name: str, extra: str = "") -> str:
    return f'<i class="fa-solid fa-{name} {extra}"></i>'


TONE = {"gray": "bg-paper text-ink ring-1 ring-line", "navy": "bg-bp text-white", "cyan": "bg-cyan-soft text-bp-2",
        "green": "bg-leaf-soft text-leaf", "amber": "bg-amber-soft text-amber", "red": "bg-rose-soft text-rose",
        "violet": "bg-violet-soft text-violet", "orange": "bg-safety-soft text-safety-dark", "hazard": "bg-hazard text-bp",
        "glass": "bg-white/10 text-white ring-1 ring-white/30"}
ORG_TONE = {"prime": "navy", "sub": "orange", "client": "cyan"}


def pill(text: str, tone: str = "gray", ic: str = "") -> str:
    return f'<span class="mp-pill {TONE.get(tone, TONE["gray"])}">{icon(ic) if ic else ""}{esc(text)}</span>'


@lru_cache(maxsize=None)
def _b64(path: str) -> str:
    return base64.b64encode(Path(path).read_bytes()).decode()


def avatar_img(key: str, size: int = 44, cls: str = "mp-av") -> str:
    return (f'<img class="{cls}" src="data:image/png;base64,{_b64(str(ASSETS / f"avatar_{key}.png"))}" '
            f'width="{size}" height="{size}" style="width:{size}px;height:{size}px" alt=""/>')


def kdate(d: dt.date) -> str:
    return f"{d.year}. {d.month}. {d.day}. ({WEEK[d.weekday()]})"


FMT_ICON = {"vtt": "closed-captioning", "srt": "film", "eml": "envelope", "docx": "file-word", "pptx": "file-powerpoint",
            "xlsx": "file-excel", "md": "file-lines", "csv": "file-csv"}


def fmt_chip(fmt: str) -> str:
    f = (fmt or "").lower()
    return f"<span class='mp-fmt f-{esc(f)}'>{icon(FMT_ICON.get(f, 'file'))}{esc(fmt)}</span>"


ROUTE_LABEL = {"lineage": ("LIN", "결정 이력", "code-branch"), "search": ("SRC", "기록 검색", "magnifying-glass"),
               "action": ("ACT", "조치 계산", "list-check"), "summary": ("SUM", "회의 요약", "align-left"),
               "policy": ("POL", "정책", "ban")}
TYPE_STYLE = {  # 회의 종류 → (기호, 색, 짧은 이름)
    "공정회의": ("circle", "#0e2a47", "공정"), "안전점검회의": ("triangle", "#1f9d6b", "안전"),
    "설계변경 협의": ("diamond", "#f26b1d", "설계"), "원가검토회의": ("square", "#6b7b8c", "원가"),
    "협력업체 조정회의": ("hex", "#2c8fc9", "조정"), "발주처 보고": ("star", "#8a5cd1", "보고"), "메일": ("mail", "#9aa8b6", "메일"),
}
STATUS_STYLE = {"유효": "ok", "대체됨": "rev", "확정으로 이어짐": "conf", "보류(미결)": "hold", "보류→결정": "conf"}


def status_chip(status: str) -> str:
    return f"<span class='mp-st st-{STATUS_STYLE.get(status, 'ok')}'>{esc(status)}</span>"


# ---------------------------------------------------------------- 공정표 스트립 (SVG → svg() 로 그린다)
def _shape(kind: str, x: float, y: float, r: float, color: str) -> str:
    if kind == "circle":
        return f'<circle cx="{x}" cy="{y}" r="{r}" fill="{color}"/>'
    if kind == "square":
        return f'<rect x="{x - r}" y="{y - r}" width="{2 * r}" height="{2 * r}" fill="{color}"/>'
    if kind == "triangle":
        return f'<path d="M{x} {y - r * 1.15}L{x + r * 1.1} {y + r * .85}H{x - r * 1.1}z" fill="{color}"/>'
    if kind == "diamond":
        return f'<path d="M{x} {y - r * 1.2}L{x + r * 1.2} {y}L{x} {y + r * 1.2}L{x - r * 1.2} {y}z" fill="{color}"/>'
    if kind == "hex":
        pts = " ".join(f"{x + r * 1.1 * c:.1f},{y + r * 1.1 * s:.1f}" for c, s in ((1, 0), (.5, .87), (-.5, .87), (-1, 0), (-.5, -.87), (.5, -.87)))
        return f'<polygon points="{pts}" fill="{color}"/>'
    if kind == "star":
        pts = " ".join(f"{x + (r * 1.3 if i % 2 == 0 else r * .55) * math.sin(i * math.pi / 5):.1f},"
                       f"{y - (r * 1.3 if i % 2 == 0 else r * .55) * math.cos(i * math.pi / 5):.1f}" for i in range(10))
        return f'<polygon points="{pts}" fill="{color}"/>'
    return (f'<rect x="{x - r * 1.2}" y="{y - r * .8}" width="{r * 2.4}" height="{r * 1.6}" rx="1.5" fill="#fff" stroke="{color}" stroke-width="1.6"/>'
            f'<path d="M{x - r * 1.2} {y - r * .8}L{x} {y + r * .2}L{x + r * 1.2} {y - r * .8}" fill="none" stroke="{color}" stroke-width="1.4"/>')


def gantt(meetings: list[dict], today: dt.date, revs: set[str] | None = None, selected: str | None = None, width: int = 1100) -> str:
    """공정표 스트립: 기준 주 6주 전 ~ 다음 주. 회의는 종류별 기호, 방금 답한 안건의 결정이 나온 회의 위에는 주황 Δ.
    좁은 화면에서는 .mp-gantt-wrap 이 가로로 스크롤한다(최소 폭 760px — 기호가 겹치지 않는 폭)."""
    mon0 = today - dt.timedelta(days=today.weekday())
    start, end = mon0 - dt.timedelta(days=42), mon0 + dt.timedelta(days=13)
    days = (end - start).days + 1
    L, R, H = 70, 14, 124
    sx = lambda d: L + (d - start).days / days * (width - L - R)  # noqa: E731
    out = [f'<div class="mp-gantt-wrap"><svg class="mp-gantt" viewBox="0 0 {width} {H}" width="100%" xmlns="http://www.w3.org/2000/svg">']
    for w in range(-6, 2):
        x0, x1 = sx(mon0 + dt.timedelta(days=7 * w)), sx(mon0 + dt.timedelta(days=7 * w + 7))
        if w == 0:
            out.append(f'<rect x="{x0:.1f}" y="18" width="{x1 - x0:.1f}" height="{H - 30}" fill="#fff0e6"/>')
        elif w % 2 == 0:
            out.append(f'<rect x="{x0:.1f}" y="18" width="{x1 - x0:.1f}" height="{H - 30}" fill="#f1f6fa"/>')
        label = "이번 주" if w == 0 else ("지난주" if w == -1 else ("다음 주" if w == 1 else f"{-w}주 전"))
        out.append(f'<text x="{(x0 + x1) / 2:.1f}" y="12" class="gw">{label} · {(mon0 + dt.timedelta(days=7 * w)):%m/%d}</text>')
        out.append(f'<line x1="{x0:.1f}" y1="18" x2="{x0:.1f}" y2="{H - 12}" stroke="#d3e0eb" stroke-width="1"/>')
    lanes = {"공정회의": 0, "안전점검회의": 1, "협력업체 조정회의": 1, "설계변경 협의": 2, "발주처 보고": 2, "원가검토회의": 3, "메일": 3}
    for i, n in enumerate(["공정", "안전·조정", "설계·보고", "원가·메일"]):
        y = 34 + i * 21
        out.append(f'<text x="8" y="{y + 4}" class="gl">{n}</text>')
        out.append(f'<line x1="{L}" y1="{y}" x2="{width - R}" y2="{y}" stroke="#dde8f1" stroke-dasharray="3 3"/>')
    for m in meetings:
        d = dt.date.fromisoformat(m["date"])
        kind, color, _ = TYPE_STYLE.get(m["meeting_type"], ("circle", "#0e2a47", ""))
        x, y = sx(d) + 6, 34 + lanes.get(m["meeting_type"], 3) * 21
        if m["doc_id"] == selected:
            out.append(f'<circle cx="{x:.1f}" cy="{y}" r="11" fill="none" stroke="#f26b1d" stroke-width="2"/>')
        out.append(f'<g><title>{esc(m["date"])} {esc(m["title"])}</title>{_shape(kind, round(x, 1), y, 5.6, color)}</g>')
        if revs and m["doc_id"] in revs:
            out.append(f'<path d="M{x + 7:.1f} {y - 13}l5 8h-10z" fill="#f26b1d"/>')
    tx = sx(today) + 6
    out.append(f'<line x1="{tx:.1f}" y1="16" x2="{tx:.1f}" y2="{H - 8}" stroke="#d64545" stroke-width="1.6" stroke-dasharray="4 3"/>')
    out.append(f'<rect x="{tx - 32:.1f}" y="{H - 16}" width="64" height="15" rx="7.5" fill="#d64545"/>'
               f'<text x="{tx:.1f}" y="{H - 5.2}" class="gt">기준일 {today:%m/%d}</text>')
    out.append("</svg></div>")
    return "".join(out)


def legend() -> str:
    items = "".join(f"<span><svg width='14' height='14' viewBox='0 0 14 14'>{_shape(k, 7, 7, 4.4, c)}</svg>{n}</span>"
                    for k, c, n in TYPE_STYLE.values())
    return (f"<div class='mp-legend'>{items}<span><svg width='14' height='14' viewBox='0 0 14 14'>"
            f"<path d='M7 2l5 9H2z' fill='#f26b1d'/></svg>결정 개정(REV)</span></div>")


# ---------------------------------------------------------------- 개정 이력표 · 표제란 · KPI
def rev_table(records: list[dict], compact: bool = False) -> str:
    """개정 이력표. 최신 REV 가 위(도면 관행). 대체된 결정 줄은 취소선."""
    rows = []
    for r in reversed(records):
        s = r["sentence"]
        text = esc(s if not compact else s[:46] + ("…" if len(s) > 46 else ""))
        rows.append(f"<tr class='{STATUS_STYLE.get(r['status'], 'ok')}'><td class='rv'><span class='mp-tri'>{r['rev']}</span></td>"
                    f"<td class='dt'>{esc(r['date'][5:])}</td><td class='tx'>{text}<div class='src'>{esc(r['meeting'])}"
                    f"{(' · ' + esc(r['speaker'])) if r.get('speaker') else ''}</div></td><td class='stc'>{status_chip(r['status'])}</td></tr>")
    return ("<div class='mp-revwrap'><table class='mp-revtab'><thead><tr><th>REV</th><th>일자</th><th>내용</th><th>상태</th></tr></thead><tbody>"
            + "".join(rows) + "</tbody></table></div>")


def title_block(user: dict, today: dt.date, scope: str, sheet: str) -> str:
    cells = [("공사명", "판교 세움바이오 R&amp;D센터 신축공사"), ("도면명", esc(sheet)),
             ("작성", f"{esc(user['name'])} · {esc(user['role'])}"), ("소속", esc(user["org"])),
             ("기준일", f"{today:%Y-%m-%d}"), ("권한", esc(" ".join(s for s in scope.split() if s != "openid")))]
    return ("<div class='mp-tblock'><div class='tb-brand'><span class='mp-mark h-6 w-6'></span><b>meet<i>pick</i></b><span>MP-"
            + today.strftime("%y%m%d") + "</span></div><div class='tb-grid'>"
            + "".join(f"<div><small>{k}</small><b>{v}</b></div>" for k, v in cells) + "</div></div>")


def kpis(items: list[tuple[str, str]], cols: str = "grid-cols-2 md:grid-cols-4") -> str:
    return (f"<div class='grid gap-3 {cols}'>" + "".join(f"<div class='mp-kpi'><span class='mp-kpi-label'>{esc(k)}</span>"
                                                         f"<b class='mp-kpi-value'>{esc(v)}</b></div>" for k, v in items) + "</div>")
