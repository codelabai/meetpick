"""meetpick 화면 부품 — '도면' 디자인 언어. (HTML/SVG 문자열을 돌려주고 ui/app.py 가 st.markdown 으로 그린다)

도면에서 가져온 장치
  공정표 스트립   6주 간트 위에 회의를 종류별 기호로 찍고 기준일을 빨간 선으로 — 회의 메타데이터를 한눈에
  개정 이력표     도면의 REV 표 그대로: 같은 안건이 다시 결정될 때마다 REV 가 올라가고, 대체된 결정에는 개정 구름
  표제란          도면 오른쪽 아래의 칸: 공사명·도면명·작성자(로그인 사용자)·기준일·권한
"""
from __future__ import annotations

import base64
import datetime as dt
import html
from functools import lru_cache
from pathlib import Path

ASSETS = Path(__file__).parent / "assets"
WEEK = "월화수목금토일"

ROUTE_LABEL = {"lineage": ("LIN", "결정 이력"), "search": ("SRC", "기록 검색"), "action": ("ACT", "조치 계산"),
               "summary": ("SUM", "회의 요약"), "policy": ("POL", "정책")}
TYPE_STYLE = {  # 회의 종류 → (기호, 색, 짧은 이름)
    "공정회의": ("circle", "#0e2a47", "공정"), "안전점검회의": ("triangle", "#1f9d6b", "안전"),
    "설계변경 협의": ("diamond", "#f26b1d", "설계"), "원가검토회의": ("square", "#6b7b8c", "원가"),
    "협력업체 조정회의": ("hex", "#2c8fc9", "조정"), "발주처 보고": ("star", "#8a5cd1", "보고"), "메일": ("mail", "#9aa8b6", "메일"),
}
STATUS_STYLE = {"유효": "ok", "대체됨": "rev", "확정으로 이어짐": "conf", "보류(미결)": "hold", "보류→결정": "conf"}

_ICONS = {
    "lineage": '<path d="M5 19V5m0 0l4 4M5 5L1 9" /><path d="M12 7h8M12 12h6M12 17h8"/>',
    "search": '<circle cx="10.5" cy="10.5" r="6"/><path d="M15 15l5 5"/>',
    "action": '<rect x="4" y="4" width="16" height="16" rx="3"/><path d="M8 12l3 3 5-6"/>',
    "summary": '<path d="M5 5h14M5 10h14M5 15h9M5 20h6"/>',
    "policy": '<circle cx="12" cy="12" r="8.5"/><path d="M6 6l12 12"/>',
    "lock": '<rect x="5" y="11" width="14" height="9" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/>',
    "people": '<circle cx="9" cy="8" r="3"/><path d="M3 20c0-3.3 2.7-6 6-6s6 2.7 6 6"/><circle cx="17" cy="9" r="2.4"/><path d="M15.5 14.4c3 0 5.5 2.4 5.5 5.6"/>',
    "clock": '<circle cx="12" cy="12" r="8.5"/><path d="M12 7v5l3 2"/>',
    "filter": '<path d="M4 5h16l-6 7v6l-4 2v-8z"/>',
    "rev": '<path d="M12 4l9 16H3z"/>',
    "doc": '<path d="M6 3h8l4 4v14H6z"/><path d="M14 3v4h4"/>',
    "handoff": '<path d="M4 17l4-4 3 3 7-7"/><path d="M14 9h4v4"/>',
    "cache": '<path d="M4 7c0-1.7 3.6-3 8-3s8 1.3 8 3-3.6 3-8 3-8-1.3-8-3z"/><path d="M4 7v10c0 1.7 3.6 3 8 3s8-1.3 8-3V7"/>',
    "warn": '<path d="M12 3l10 18H2z"/><path d="M12 10v5M12 18v.5"/>',
}


def icon(name: str, size: int = 18, color: str = "currentColor") -> str:
    return (f'<svg class="ic" width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" stroke="{color}" '
            f'stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round">{_ICONS[name]}</svg>')


@lru_cache(maxsize=None)
def _b64(path: str) -> str:
    return base64.b64encode(Path(path).read_bytes()).decode()


def mark(size: int = 36) -> str:
    svg = (ASSETS / "mark.svg").read_text(encoding="utf-8")
    return f'<img class="mark" src="data:image/svg+xml;base64,{base64.b64encode(svg.encode()).decode()}" width="{size}" height="{size}" alt=""/>'


def avatar_img(key: str, size: int = 44, cls: str = "av") -> str:
    return f'<img class="{cls}" src="data:image/png;base64,{_b64(str(ASSETS / f"avatar_{key}.png"))}" width="{size}" height="{size}" alt=""/>'


def kdate(d: dt.date) -> str:
    return f"{d.year}. {d.month}. {d.day}. ({WEEK[d.weekday()]})"


def fmt_chip(fmt: str) -> str:
    return f"<span class='fmt f-{html.escape(fmt.lower())}'>{html.escape(fmt)}</span>"


def status_chip(status: str) -> str:
    return f"<span class='st st-{STATUS_STYLE.get(status, 'ok')}'>{html.escape(status)}</span>"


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
        pts = " ".join(f"{x + r * 1.1 * c},{y + r * 1.1 * s}" for c, s in ((1, 0), (.5, .87), (-.5, .87), (-1, 0), (-.5, -.87), (.5, -.87)))
        return f'<polygon points="{pts}" fill="{color}"/>'
    if kind == "star":
        import math
        pts = " ".join(f"{x + (r * 1.3 if i % 2 == 0 else r * .55) * math.sin(i * math.pi / 5)},"
                       f"{y - (r * 1.3 if i % 2 == 0 else r * .55) * math.cos(i * math.pi / 5)}" for i in range(10))
        return f'<polygon points="{pts}" fill="{color}"/>'
    return (f'<rect x="{x - r * 1.2}" y="{y - r * .8}" width="{r * 2.4}" height="{r * 1.6}" rx="1.5" fill="#fff" stroke="{color}" stroke-width="1.6"/>'
            f'<path d="M{x - r * 1.2} {y - r * .8}L{x} {y + r * .2}L{x + r * 1.2} {y - r * .8}" fill="none" stroke="{color}" stroke-width="1.4"/>')


def gantt(meetings: list[dict], today: dt.date, decisions: dict[str, int] | None = None, width: int = 1100,
          selected: str | None = None) -> str:
    """공정표 스트립: 기준 주 6주 전 ~ 다음 주. 회의는 종류별 기호, 결정이 바뀐 회의 위에는 주황 Δ."""
    mon0 = today - dt.timedelta(days=today.weekday())
    start, end = mon0 - dt.timedelta(days=42), mon0 + dt.timedelta(days=13)
    days = (end - start).days + 1
    L, R, H = 54, 14, 118
    sx = lambda d: L + (d - start).days / days * (width - L - R)  # noqa: E731
    out = [f'<svg class="gantt" viewBox="0 0 {width} {H}" width="100%" preserveAspectRatio="none" xmlns="http://www.w3.org/2000/svg">']
    for w in range(-6, 2):
        x0, x1 = sx(mon0 + dt.timedelta(days=7 * w)), sx(mon0 + dt.timedelta(days=7 * w + 7))
        if w % 2 == 0:
            out.append(f'<rect x="{x0}" y="18" width="{x1 - x0}" height="{H - 30}" fill="#eef4f9"/>')
        label = "이번 주" if w == 0 else ("지난주" if w == -1 else ("다음 주" if w == 1 else f"{-w}주 전"))
        out.append(f'<text x="{(x0 + x1) / 2}" y="12" class="gw">{label} · {(mon0 + dt.timedelta(days=7 * w)):%m/%d}</text>')
        out.append(f'<line x1="{x0}" y1="18" x2="{x0}" y2="{H - 12}" stroke="#c9d8e6" stroke-width="1"/>')
    lanes = {"공정회의": 0, "안전점검회의": 1, "협력업체 조정회의": 1, "설계변경 협의": 2, "발주처 보고": 2, "원가검토회의": 3, "메일": 3}
    lane_name = ["공정", "안전·조정", "설계·보고", "원가·메일"]
    for i, n in enumerate(lane_name):
        y = 32 + i * 21
        out.append(f'<text x="6" y="{y + 4}" class="gl">{n}</text>')
        out.append(f'<line x1="{L}" y1="{y}" x2="{width - R}" y2="{y}" stroke="#dde8f1" stroke-dasharray="3 3"/>')
    for m in meetings:
        d = dt.date.fromisoformat(m["date"])
        kind, color, _ = TYPE_STYLE.get(m["meeting_type"], ("circle", "#0e2a47", ""))
        x, y = sx(d) + 6, 32 + lanes.get(m["meeting_type"], 3) * 21
        sel = m["doc_id"] == selected
        if sel:
            out.append(f'<circle cx="{x}" cy="{y}" r="11" fill="none" stroke="#f26b1d" stroke-width="2"/>')
        out.append(f'<g><title>{html.escape(m["date"])} {html.escape(m["title"])}</title>{_shape(kind, x, y, 5.6, color)}</g>')
        if decisions and decisions.get(m["doc_id"]):
            out.append(f'<path d="M{x + 7} {y - 13}l5 8h-10z" fill="#f26b1d"/>')
    tx = sx(today) + 6
    out.append(f'<line x1="{tx}" y1="16" x2="{tx}" y2="{H - 8}" stroke="#d64545" stroke-width="1.6" stroke-dasharray="4 3"/>')
    out.append(f'<rect x="{tx - 30}" y="{H - 16}" width="60" height="14" rx="3" fill="#d64545"/>'
               f'<text x="{tx}" y="{H - 5.5}" class="gt">기준일 {today:%m/%d}</text>')
    out.append("</svg>")
    return "".join(out)


def legend() -> str:
    items = "".join(f"<span><svg width='14' height='14' viewBox='0 0 14 14'>{_shape(k, 7, 7, 4.4, c)}</svg>{n}</span>"
                    for k, c, n in TYPE_STYLE.values())
    return (f"<div class='legend'>{items}<span><svg width='14' height='14' viewBox='0 0 14 14'>"
            f"<path d='M7 2l5 9H2z' fill='#f26b1d'/></svg>결정 개정(REV)</span></div>")


def rev_table(records: list[dict], compact: bool = False) -> str:
    """개정 이력표. 최신 REV 가 위(도면 관행). 대체된 결정 줄에는 개정 구름 표시."""
    rows = []
    for r in reversed(records):
        cloud = " cloud" if r["status"] == "대체됨" else ""
        text = html.escape(r["sentence"] if not compact else r["sentence"][:46] + ("…" if len(r["sentence"]) > 46 else ""))
        rows.append(f"<tr class='{STATUS_STYLE.get(r['status'], 'ok')}{cloud}'><td class='rv'><span class='tri'>{r['rev']}</span></td>"
                    f"<td class='dt'>{r['date'][5:]}</td><td class='tx'>{text}<div class='src'>{html.escape(r['meeting'])}"
                    f"{(' · ' + html.escape(r['speaker'])) if r.get('speaker') else ''}</div></td><td>{status_chip(r['status'])}</td></tr>")
    return ("<table class='revtab'><thead><tr><th>REV</th><th>일자</th><th>내용</th><th>상태</th></tr></thead><tbody>"
            + "".join(rows) + "</tbody></table>")


def title_block(user: dict, today: dt.date, scope: str, sheet: str) -> str:
    cells = [("공사명", "판교 세움바이오 R&amp;D센터 신축공사"), ("도면명", html.escape(sheet)),
             ("작성", f"{html.escape(user['name'])} · {html.escape(user['role'])}"), ("소속", html.escape(user["org"])),
             ("기준일", f"{today:%Y-%m-%d}"), ("권한", html.escape(" ".join(s for s in scope.split() if s != "openid")))]
    return ("<div class='tblock'><div class='tb-brand'>" + mark(26) + "<b>meet<i>pick</i></b><span>MP-" + today.strftime("%y%m%d")
            + "</span></div><div class='tb-grid'>" + "".join(f"<div><small>{k}</small><b>{v}</b></div>" for k, v in cells) + "</div></div>")


def ref_strip(n: int = 8) -> str:
    """도면 테두리의 좌표 눈금(A B C …)."""
    return "<div class='refstrip'>" + "".join(f"<span>{chr(65 + i)}</span>" for i in range(n)) + "</div>"


def cover_drawing() -> str:
    """로그인 표지의 청사진 일러스트: 골조 공사 중인 건물 + 타워크레인 + 치수선 + 개정 구름."""
    floors = "".join(f'<rect x="70" y="{230 - i * 32}" width="190" height="30" fill="none" stroke="#bfe3f7" stroke-width="1.6"/>'
                     f'<text x="64" y="{250 - i * 32}" class="cd-t" text-anchor="end">{i + 1}F</text>' for i in range(5))
    cols = "".join(f'<line x1="{70 + j * 38}" y1="102" x2="{70 + j * 38}" y2="260" stroke="#7fc4ea" stroke-width="1.2"/>' for j in range(6))
    return f"""<svg class="cover" viewBox="0 0 420 300" xmlns="http://www.w3.org/2000/svg">
  <defs><pattern id="g" width="14" height="14" patternUnits="userSpaceOnUse"><path d="M14 0H0V14" fill="none" stroke="#1f4a73" stroke-width=".6"/></pattern></defs>
  <rect width="420" height="300" fill="#0e2a47"/><rect width="420" height="300" fill="url(#g)"/>
  <line x1="20" y1="262" x2="400" y2="262" stroke="#bfe3f7" stroke-width="2"/>
  {floors}{cols}
  <rect x="70" y="70" width="190" height="30" fill="none" stroke="#f26b1d" stroke-width="1.6" stroke-dasharray="5 4"/>
  <text x="78" y="90" class="cd-t" fill="#ffb07a">6F 계획</text>
  <line x1="320" y1="262" x2="320" y2="40" stroke="#ffffff" stroke-width="3"/>
  <path d="M320 44h-200M320 44h60" stroke="#ffffff" stroke-width="2.4"/>
  <path d="M320 44l-200 0M330 44l-10-14-10 14" stroke="#ffffff" stroke-width="1.4" fill="none"/>
  <rect x="368" y="44" width="18" height="16" fill="#ffffff"/>
  <line x1="190" y1="44" x2="190" y2="88" stroke="#ffffff" stroke-width="1.2"/><rect x="180" y="88" width="20" height="10" fill="#f26b1d"/>
  <path d="M300 262l20-30 20 30" stroke="#ffffff" stroke-width="1.6" fill="none"/>
  <line x1="70" y1="280" x2="260" y2="280" stroke="#7fc4ea" stroke-width="1"/><path d="M70 276v8M260 276v8" stroke="#7fc4ea"/>
  <text x="165" y="294" class="cd-t" text-anchor="middle">42,600</text>
  <path d="M168 170q14-10 26 0q12-12 24 2q10 10-2 22q8 14-10 18q-8 14-24 4q-16 8-22-8q-14-6-6-20q-6-14 14-18z" fill="rgba(242,107,29,.12)" stroke="#f26b1d" stroke-width="1.8"/>
  <path d="M198 176l12 21h-24z" fill="#f26b1d"/><text x="198" y="193" text-anchor="middle" fill="#0e2a47" font-size="10" font-weight="800">3</text>
  <text x="20" y="26" class="cd-t" fill="#ffb07a">REV 3 · 3층 슬래브 타설일 — 지금 유효한 결정</text>
  <text x="20" y="40" class="cd-t">우천 예보 · 레미콘 공장 고장으로 두 번 변경</text>
</svg>"""
